// The two built files: exact bytes, exact template, and the bundle in workerd, the open-source runtime of Cloudflare Workers.
// Needs Linux, `npm run build` before it and a network with only loopback:
//   npm run build && python3 ../../tests/offline.py npm run test:bundle

import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { createSocket } from "node:dgram";
import { once } from "node:events";
import {
  cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync,
} from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, relative } from "node:path";
import test, { after } from "node:test";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import workerd from "workerd";
import { createTools } from "./core.mjs";

const FOLDER = dirname(fileURLToPath(import.meta.url));
const ROOT = join(FOLDER, "../..");
const SERVED = join(FOLDER, "dist/server/index.js");
// Written here a second time, so that a changed number in build.mjs does not go unnoticed.
const BUILT = {
  "dist/.openai/hosting.json": [58, "8aeb7068a0f24efc07fd7c95006ce71b6d9d2abc137fc41682d27faac09c4c27"],
  "dist/server/index.js": [354396, "909cdbc0286d48b7631848d156f7ef2d8fee4480b7f69a88c75b925f1df96986"],
};
// The new frozen files of EPV-016.
const FROZEN = {
  "http_cases_prehosting.json": "15accf8277a283d3917af381d978af07918db84a0bfc572bcd110749ccc81815",
  "access_request.json": "5c64dcd6ce00950ce0c8aff401de897149924e1d677609f59ddde00906a4572a",
};
// The commands of the handoff for the proof of access, written here a second time.
const COMMANDS = `curl -q -sS -i --max-time 20 "https://SITE/"
curl -q -sS -i --max-time 20 "https://SITE/data.json"
curl -q -sS -i --max-time 20 "https://SITE/mcp"
curl -q -sS -i --max-time 20 -X POST -H "content-type: application/json" -d "{}" "https://SITE/mcp"
curl -q -sS -i --max-time 20 -X POST -H "content-type: application/json" -H "accept: application/json, text/event-stream" -H "mcp-protocol-version: 2026-07-28" -H "mcp-method: server/discover" -d "@access_request.json" "https://SITE/mcp"
`;
// The fields that the owner compares in the handoff.
const SHOWN = ["synthetic", "individual_estimate", "reason", "district", "area_m2", "price_eur", "asking_eur_m2", "median_eur_m2",
  "diff_pct", "distance_sd", "count", "area_reference", "group_dispersion_band"];
const SOURCES = ["build.mjs", "worker.mjs", "core.mjs", "data.json", "hosting.template.json", "package.json"];
const VERSION = "2026-07-28";
const HEAP_64 = ["--max-old-space-size=64"];

const load = (name) => JSON.parse(readFileSync(join(FOLDER, name)));
const DATA = load("data.json");
const CASES = [["http_cases.json", 57], ["http_cases_supplement.json", 37], ["http_cases_prehosting.json", 49]];

// Elsewhere the file is skipped, but never in CI.
const options = { timeout: 60_000, skip: process.platform === "linux" || process.env.CI ? false : "only on Linux" };

const directory = mkdtempSync(join(tmpdir(), "epv-bundle-"));
const running = new Set();
process.on("exit", () => {
  for (const child of running) child.kill("SIGKILL");
  rmSync(directory, { recursive: true, force: true });
});
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(signal, () => process.exit(1));
after(() => Promise.all([...running].map(stop)));

/** Fail if this process could reach another computer. Connecting a UDP socket sends no packet. */
async function requireIsolation() {
  for (const [type, address] of [["udp4", "192.0.2.1"], ["udp6", "2001:db8::1"]]) {
    const socket = createSocket(type);
    const error = await new Promise((resolve) => {
      socket.on("error", resolve);
      socket.connect(9, address, resolve);
    });
    socket.close();
    const closed = ["ENETUNREACH", "EHOSTUNREACH", ...(type === "udp6" ? ["EAFNOSUPPORT", "EADDRNOTAVAIL"] : [])];
    assert.ok(closed.includes(error?.code), "no isolation, no execution: use python3 tests/offline.py COMMAND ... on Linux");
  }
}

/** Stop a process and wait until its output is complete. */
async function stop(child) {
  if (!running.has(child)) return;
  const closed = once(child, "close");
  child.kill("SIGTERM");
  const timer = setTimeout(() => child.kill("SIGKILL"), 5000);
  await closed;
  clearTimeout(timer);
}

let configurations = 0;
/**
 * Serve one module with workerd on a free port of 127.0.0.1. The Worker gets no binding, and its only way out is a network
 * that allows the given addresses, normally none. With `trap` its way out is a Worker that writes TRAP for each request.
 */
async function serve(module, { v8Flags = [], allow = [], trap = false } = {}) {
  await requireIsolation();
  const list = (values) => `[${values.map((value) => JSON.stringify(value)).join(", ")}]`;
  const worker = (path, outbound) => `(modules = [(name = "index.js", esModule = embed ${JSON.stringify(relative(directory, path))})],
      compatibilityDate = "2026-12-01", globalOutbound = "${outbound}")`;
  const services = [
    `(name = "adapter", worker = ${worker(module, trap ? "trap" : "internet")})`,
    `(name = "internet", network = (allow = ${list(allow)}))`, // replaces the default service with this name
  ];
  if (trap) services.push(`(name = "trap", worker = ${worker(store("trap.js", TRAP), "internet")})`);
  const configuration = join(directory, `config-${configurations += 1}.capnp`);
  writeFileSync(configuration, `using Workerd = import "/workerd/workerd.capnp";
const config :Workerd.Config = (
  v8Flags = ${list(v8Flags)},
  services = [${services.join(",\n    ")}],
  sockets = [(name = "http", address = "127.0.0.1:0", http = (forwardedProtoHeader = "x-forwarded-proto"), service = "adapter")],
);\n`);
  // The binary itself, not its Node wrapper, which would not pass on a signal. No variable of this process gets in.
  const child = spawn(workerd.default, ["serve", "--control-fd=3", configuration], { env: {}, stdio: ["ignore", "pipe", "pipe", "pipe"] });
  running.add(child);
  const server = { child, output: "", port: undefined, stop: () => stop(child) };
  for (const stream of [child.stdout, child.stderr]) stream.setEncoding("utf8").on("data", (text) => { server.output += text; });
  server.port = await new Promise((resolve, reject) => {
    let control = "";
    child.stdio[3].setEncoding("utf8").on("data", (text) => {
      control += text;
      for (const line of control.split("\n").slice(0, -1)) {
        const { event, socket, port } = JSON.parse(line);
        if (event === "listen" && socket === "http") resolve(port);
      }
    });
    child.on("error", reject);
    child.on("close", () => {
      running.delete(child);
      reject(new Error(`workerd ended: ${server.output}`));
    });
  });
  return server;
}

/** Write a small Worker for a check of the checks and return its path. */
function store(name, code) {
  writeFileSync(join(directory, name), code);
  return join(directory, name);
}

const TRAP = `export default { fetch() { console.log("TRAP"); return new Response("passed"); } };`;

function bodyOf({ body, body_hex, pad_to }) {
  if (body_hex !== undefined) return Buffer.from(body_hex, "hex");
  return pad_to === undefined ? body : body.padEnd(pad_to);
}

/** Open one request as the proxy of https://pilot.invalid would. */
function open(server, { method, path, headers }, agent = false) {
  const request = http.request({
    host: "127.0.0.1", port: server.port, agent, method, path,
    headers: { ...headers, host: "pilot.invalid", "x-forwarded-proto": "https" },
  });
  request.setTimeout(20_000, () => request.destroy(new Error("no answer")));
  return request;
}

async function receive(request) {
  const [response] = await once(request, "response");
  let text = "";
  for await (const part of response.setEncoding("utf8")) text += part;
  return { status: response.statusCode, headers: response.headers, text };
}

function send(server, item, agent) {
  const request = open(server, item, agent);
  request.end(bodyOf(item));
  return receive(request);
}

/** Check what holds for every answer of the adapter and return its status and JSON, null without a body. */
function read({ status, headers, text }) {
  assert.equal(headers["cache-control"], "no-store");
  assert.deepEqual(Object.keys(headers).filter((name) => name === "set-cookie" || name.startsWith("access-control-")), []);
  assert.doesNotMatch(text + JSON.stringify(headers), /PRIVATE/);
  assert.equal(headers["content-type"], text === "" ? undefined : "application/json");
  return { status, json: text === "" ? null : JSON.parse(text) };
}

/** One request as a client of this protocol sends it. */
function post(method, params = {}, id = "t-1") {
  const _meta = {
    "io.modelcontextprotocol/protocolVersion": VERSION,
    "io.modelcontextprotocol/clientInfo": { name: "test", version: "1" },
    "io.modelcontextprotocol/clientCapabilities": {},
  };
  return {
    method: "POST",
    path: "/mcp",
    headers: {
      "content-type": "application/json",
      accept: "application/json, text/event-stream",
      "mcp-protocol-version": VERSION,
      "mcp-method": method,
      ...(params.name !== undefined && { "mcp-name": params.name }),
    },
    body: JSON.stringify({ jsonrpc: "2.0", id, method, params: { _meta, ...params } }),
  };
}

/** Return the files in dist/ of a folder with size and hash. */
function built(folder) {
  const dist = join(folder, "dist");
  if (!existsSync(dist)) return {};
  return Object.fromEntries(readdirSync(dist, { recursive: true, withFileTypes: true })
    .filter((entry) => !entry.isDirectory())
    .map((entry) => join(entry.parentPath, entry.name))
    .map((path) => [relative(folder, path), readFileSync(path)])
    .map(([name, bytes]) => [name, [bytes.length, createHash("sha256").update(bytes).digest("hex")]]));
}

/** Copy the sources to a new folder, build there from another working directory and return what happened. */
function buildIn(name, change = () => {}) {
  const folder = join(directory, name);
  mkdirSync(folder, { recursive: true });
  for (const file of SOURCES) cpSync(join(FOLDER, file), join(folder, file));
  symlinkSync(join(FOLDER, "node_modules"), join(folder, "node_modules"));
  change(folder);
  const { status, stdout } = spawnSync(process.execPath, [join(folder, "build.mjs")], { cwd: directory, encoding: "utf8" });
  return { status, stdout, files: built(folder) };
}

test("T4: every build gives the same two files", options, async (t) => {
  await t.test("the files in dist", () => {
    assert.ok(existsSync(SERVED), "run `npm run build` first");
    assert.deepEqual(built(FOLDER), BUILT);
  });
  for (const name of ["one", "two/with a space/õ"]) {
    await t.test(`a build in ${name}`, () => {
      const { status, stdout, files } = buildIn(name, (folder) => {
        mkdirSync(join(folder, "dist/server"), { recursive: true });
        writeFileSync(join(folder, "dist/server/old.js"), "PRIVATE");
      });
      assert.equal(status, 0);
      assert.deepEqual(files, BUILT); // the old file is gone too
      for (const [file, [size, digest]] of Object.entries(BUILT)) assert.ok(stdout.includes(`${file}: ${size} bytes, SHA-256 ${digest}`));
    });
  }
  for (const file of ["worker.mjs", "core.mjs", "data.json", "hosting.template.json"]) {
    await t.test(`no build with another ${file}`, () => {
      const { status, files } = buildIn(`other-${file}`, (folder) => {
        const text = readFileSync(join(folder, file), "utf8");
        const changed = { "worker.mjs": ["65536", "65537"], "core.mjs": ["2999", "2998"], "data.json": ["2000.00", "2000.01"] };
        const [from, to] = changed[file] ?? ["null", "true"];
        assert.ok(text.includes(from));
        writeFileSync(join(folder, file), text.replace(from, to));
      });
      assert.notEqual(status, 0);
      assert.deepEqual(files, {});
    });
  }
  await t.test("no build with a Node module", () => {
    const { status, files } = buildIn("other-module", (folder) => {
      const text = readFileSync(join(folder, "worker.mjs"), "utf8");
      writeFileSync(join(folder, "worker.mjs"), `import { env } from "node:process";\nif (env === null) throw env;\n${text}`);
    });
    assert.notEqual(status, 0);
    assert.deepEqual(files, {});
  });
});

test("T5: the template holds only three settings, and Git no built or named file", options, () => {
  const template = load("hosting.template.json");
  assert.deepEqual(template, { d1: null, r2: null, capabilities: ["mcp"] });
  const git = (...values) => {
    const { status, stdout } = spawnSync("git", ["-C", ROOT, ...values], { encoding: "utf8" });
    assert.equal(status, 0, `git ${values[0]}`);
    return stdout.split(/[\0\n]/).filter(Boolean);
  };
  const tracked = git("ls-files", "-z");
  assert.ok(tracked.includes("pilot/sites/hosting.template.json"));
  assert.deepEqual(tracked.filter((path) => /(^|\/)(hosting\.json$|dist\/|\.openai\/|node_modules\/)/i.test(path)), []);
  const ignored = ["pilot/sites/dist/server/index.js", "pilot/sites/dist/.openai/hosting.json", "pilot/sites/.openai/hosting.json",
    "node_modules/x"];
  assert.deepEqual(git("check-ignore", "--no-index", ...ignored), ignored);
});

/** Send all frozen cases one after the other and compare every answer. */
async function compareAll(t, server) {
  for (const [file, number] of CASES) {
    const cases = load(file);
    assert.equal(cases.length, number);
    let compared = 0;
    for (const item of cases) {
      await t.test(`${file}: ${item.name}`, async () => {
        assert.deepEqual(read(await send(server, item)), item.expected);
        compared += 1;
      });
    }
    assert.equal(compared, number);
  }
}

let output; // of workerd during T6
test("T6: all 57, 37 and 49 cases over HTTP", options, async (t) => {
  const server = await serve(SERVED);
  try {
    await compareAll(t, server);
  } finally {
    await server.stop();
    output = server.output;
  }
});

test("T7: a body that does not end", options, async (t) => {
  const server = await serve(SERVED);
  const request = open(server, post("tools/list"));
  request.setHeader("transfer-encoding", "chunked");
  const answered = receive(request);
  let waiting = true;
  let sent = 0;
  const done = answered.finally(() => { waiting = false; });
  done.catch(() => {}); // the same failure is thrown below
  // Slowly, so that the count is what the adapter was given and not what fits into the buffers of the system.
  while (waiting && sent < 1_000_000) {
    request.write(Buffer.alloc(4096, " "));
    sent += 4096;
    await sleep(10);
  }
  if (waiting) request.destroy(new Error(`no answer after ${sent} bytes`));
  assert.deepEqual(read(await answered), { status: 413, json: null });
  assert.equal(request.getHeader("content-length"), undefined);
  assert.equal(request.writableEnded, false);
  assert.ok(sent > 65536 && sent < 1_000_000, `${sent} bytes`);
  t.diagnostic(`413 after ${sent} bytes`);
  request.on("error", () => {});
  request.destroy();
  const { status, json } = read(await send(server, post("tools/list")));
  assert.equal(status, 200);
  assert.deepEqual(json.result.tools, DATA.tools);
  await server.stop();
});

test("T8: 1000 calls with 50 rows, 50 at a time, with a heap of 64 MB", options, async (t) => {
  await t.test("the adapter", async (t) => {
    const results = createTools(DATA);
    const districts = [...new Set(DATA.rows.map(({ district }) => district))];
    const batches = Array.from({ length: 50 }, (_, batch) => ({
      listings: Array.from({ length: 50 }, (_, row) => ({
        district: districts[(batch + row) % 8],
        area_m2: `${10 + (batch * 7 + row * 13) % 240}.${String((batch + row) % 100).padStart(2, "0")}`,
        price_eur: 60000 + batch * 1009 + row * 4999,
        label: `A${batch}`,
      })),
    }));
    const expected = batches.map((batch) => results.call("rank_listings", batch));
    const server = await serve(SERVED, { v8Flags: HEAP_64 });
    const agent = new http.Agent({ keepAlive: true, maxSockets: 50 });
    let correct = 0;
    for (let round = 0; round < 20; round += 1) {
      await Promise.all(batches.map(async (batch, index) => {
        const id = `${round}-${index}`;
        const { status, json } = read(await send(server, post("tools/call", { name: "rank_listings", arguments: batch }, id), agent));
        assert.equal(status, 200);
        assert.equal(json.id, id);
        assert.deepEqual(json.result.structuredContent, expected[index]);
        assert.deepEqual(json.result.content, [{ type: "text", text: JSON.stringify(expected[index]) }]);
        correct += 1;
      }));
    }
    agent.destroy();
    assert.equal(correct, 1000);
    const [, peak] = /^VmHWM:\s+([0-9]+) kB$/m.exec(readFileSync(`/proc/${server.child.pid}/status`, "utf8"));
    t.diagnostic(`peak memory of the workerd process: ${(peak / 1024).toFixed(1)} MB`);
    await server.stop();
  });
  // 188 lists of 100000 fractions with 8 bytes each: 150 MB of the heap.
  const holder = store("holder.js", `const held = [];
export default { fetch() {
  while (held.length < 188) held.push(new Array(100000).fill(held.length + 0.5));
  return new Response(String(held.length * held[0].length * 8));
} };`);
  await t.test("control: 150 MB fail with this heap", async () => {
    const server = await serve(holder, { v8Flags: HEAP_64 });
    await assert.rejects(send(server, { method: "GET", path: "/" }), "150 MB fit, so the limit has no effect");
    await server.stop();
    assert.match(server.output, /heap out of memory/);
  });
  await t.test("control: 150 MB fit without the setting", async () => {
    const server = await serve(holder);
    assert.equal((await send(server, { method: "GET", path: "/" })).text, "150400000");
    await server.stop();
  });
});

test("T9: no binding, no way out, no output", options, async (t) => {
  await t.test("no output during T6", () => assert.equal(output, ""));
  await t.test("not even an attempt to get out", async (t) => {
    const server = await serve(SERVED, { trap: true });
    await compareAll(t, server);
    await server.stop();
    assert.equal(server.output, "");
  });

  let reached = 0;
  const target = http.createServer((_, response) => { reached += 1; response.end("reached"); });
  target.listen(0, "127.0.0.1");
  await once(target, "listening");
  t.after(() => target.close());
  const { port } = target.address();
  const control = store("control.js", `import { connect } from "cloudflare:sockets";
const outcome = async (action) => { try { await action(); return "passed"; } catch { return "blocked"; } };
export default { async fetch(request, env) {
  console.log("SEEN");
  return Response.json({
    url: request.url,
    bindings: Object.keys(env),
    fetch: await outcome(async () => (await fetch("http://127.0.0.1:${port}/")).text()),
    connect: await outcome(() => connect("127.0.0.1:${port}").opened),
  });
} };`);
  const ask = async (settings) => {
    const server = await serve(control, settings);
    const { text } = await send(server, { method: "GET", path: "/x" });
    await server.stop();
    return { ...JSON.parse(text), output: server.output };
  };
  await t.test("control: console.log would be seen, fetch is blocked", async () => {
    const { output: seen, ...rest } = await ask();
    assert.deepEqual(rest, { url: "https://pilot.invalid/x", bindings: [], fetch: "blocked", connect: "blocked" });
    assert.match(seen, /SEEN/);
    assert.equal(reached, 0);
  });
  await t.test("control: the same Worker gets out if the network allows it", async () => {
    const { fetch, connect } = await ask({ allow: ["local"] });
    assert.deepEqual({ fetch, connect }, { fetch: "passed", connect: "passed" });
    assert.equal(reached, 1);
  });
  await t.test("control: a hidden attempt would be seen", async () => {
    const server = await serve(store("hidden.js", `export default { fetch() {
  fetch("https://other.invalid/").catch(() => {});
  return new Response("done");
} };`), { trap: true });
    assert.equal((await send(server, { method: "GET", path: "/" })).text, "done");
    await server.stop();
    assert.match(server.output, /TRAP/);
  });
});

/** Return the one case of EPV-016 with this name. */
function prehosting(name) {
  const found = load("http_cases_prehosting.json").filter((item) => item.name === name);
  assert.equal(found.length, 1, name);
  return found[0];
}

// T10 and T11 are T2 and T3 of the EPV-016 contract. Its T1 is the third file in T6 and T9.
test("T10: the handoff has the exact commands, arguments and fields", () => {
  const handoff = readFileSync(join(FOLDER, "HANDOFF.md"), "utf8");
  const blocks = [...handoff.matchAll(/^```(.*)\n([^]*?)^```$/gm)].map(([, language, text]) => ({ language, text }));
  const { body, expected } = prehosting("proof: one assessment");
  const result = expected.json.result.structuredContent;
  // As text, so that a second value for the same name does not go unnoticed.
  const json = (value) => ({ language: "json", text: `${JSON.stringify(value, null, 2)}\n` });
  assert.deepEqual(blocks, [
    { language: "sh", text: COMMANDS },
    json(JSON.parse(body).params.arguments),
    json(Object.fromEntries(SHOWN.map((name) => [name, result[name]]))),
  ]);
});

test("T11: the new frozen files are unchanged, and the request of command 5 is the one of the cases", () => {
  for (const [name, digest] of Object.entries(FROZEN)) {
    assert.equal(createHash("sha256").update(readFileSync(join(FOLDER, name))).digest("hex"), digest, name);
  }
  assert.equal(readFileSync(join(FOLDER, "access_request.json"), "utf8"), `${prehosting("proof: discover").body}\n`);
});
