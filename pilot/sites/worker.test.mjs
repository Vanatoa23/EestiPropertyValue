// The adapter as a Worker runs it: one minified file without Node modules. No test opens a port or a connection.
// Run: node --disallow-code-generation-from-strings --max-old-space-size=64 worker.test.mjs

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test, { after } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { Client, StreamableHTTPClientTransport } from "@modelcontextprotocol/client";
import { build } from "esbuild";
import { createTools } from "./core.mjs";

const HOST = "https://pilot.invalid";
const VERSION = "2026-07-28";
const IDENTITY = ["oai-authenticated-user-id", "oai-authenticated-user-email", "oai-authenticated-user-full-name"];
const READABLE = ["origin", "content-type", "accept", "mcp-protocol-version", "mcp-method", "mcp-name"];
const FLAT = { district: "Kesklinn", area_m2: 50, price_eur: 90000 };

const load = (name) => JSON.parse(readFileSync(new URL(name, import.meta.url)));
const DATA = load("data.json");
const CASES = load("http_cases.json");

const directory = mkdtempSync(join(tmpdir(), "epv-sites-"));
after(() => rmSync(directory, { recursive: true }));

/** Bundle the adapter for a Worker, with other data if given. A Node module would stop the build. */
async function bundle(data) {
  const other = {
    name: "other-data",
    setup: (hooks) => hooks.onLoad({ filter: /[\\/]data\.json$/ }, () => ({ contents: JSON.stringify(data), loader: "json" })),
  };
  const { outputFiles: [file], metafile, warnings } = await build({
    entryPoints: [fileURLToPath(new URL("worker.mjs", import.meta.url))],
    bundle: true, minify: true, format: "esm", platform: "neutral", conditions: ["workerd", "worker"],
    write: false, metafile: true, logLevel: "silent", plugins: data === undefined ? [] : [other],
  });
  assert.deepEqual(warnings, []);
  return { bytes: file.contents, imports: Object.values(metafile.outputs).flatMap((output) => output.imports) };
}

let copies = 0;
function store({ bytes }) {
  const path = join(directory, `worker-${copies += 1}.mjs`);
  writeFileSync(path, bytes);
  return pathToFileURL(path).href;
}

/** Import a new copy of a bundle, so that it starts anew. It stays in memory until the process ends. */
const start = async (bundled) => (await import(store(bundled))).default;

const BUNDLE = await bundle();
const worker = await start(BUNDLE);

function bodyOf({ body, body_hex, pad_to }) {
  if (body_hex !== undefined) return Buffer.from(body_hex, "hex");
  return pad_to === undefined ? body : body.padEnd(pad_to);
}

const requestFor = (item) => new Request(HOST + item.path, { method: item.method, headers: item.headers, body: bodyOf(item) });

/** Check what holds for every answer and return its status and JSON, null without a body. */
async function read(response) {
  const names = [...response.headers.keys()];
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(names.filter((name) => name === "set-cookie" || name.startsWith("access-control-")), []);
  const text = await response.text();
  assert.doesNotMatch(text + JSON.stringify([...response.headers]), /PRIVATE/);
  if (text === "") {
    assert.equal(response.headers.get("content-type"), null);
    return { status: response.status, json: null };
  }
  assert.equal(response.headers.get("content-type"), "application/json");
  return { status: response.status, json: JSON.parse(text) };
}

const META = {
  "io.modelcontextprotocol/protocolVersion": VERSION,
  "io.modelcontextprotocol/clientInfo": { name: "test", version: "1" },
  "io.modelcontextprotocol/clientCapabilities": {},
};

/** One message as a client of this protocol sends it. A header given as null is left out. */
function post(message, headers = {}, body = JSON.stringify(message)) {
  const all = {
    "content-type": "application/json",
    accept: "application/json, text/event-stream",
    "mcp-protocol-version": VERSION,
    "mcp-method": message.method,
    ...(typeof message.params?.name === "string" && { "mcp-name": message.params.name }),
    ...headers,
  };
  const kept = Object.entries(all).filter(([, value]) => typeof value === "string");
  return new Request(`${HOST}/mcp`, { method: "POST", headers: kept, body, duplex: "half" });
}

const message = (method, params = {}, id = "t-1") => ({ jsonrpc: "2.0", id, method, params: { _meta: META, ...params } });
const call = (name, values, id) => message("tools/call", { name, arguments: values }, id);
const error = (status, code, text, { id = "t-1", data } = {}) =>
  ({ status, json: { jsonrpc: "2.0", id, error: { code, message: text, ...(data && { data }) } } });
const unsupported = (requested) =>
  error(400, -32022, "Unsupported protocol version", { data: { supported: [VERSION], requested } });

test("the tests run with the limits of a Worker", () => {
  assert.throws(() => new Function("return 1"), EvalError);
  assert.ok(process.execArgv.includes("--max-old-space-size=64"));
});

test("rule 10: size and no Node module", (t) => {
  t.diagnostic(`bundle: ${BUNDLE.bytes.length} bytes`);
  assert.ok(BUNDLE.bytes.length <= 1_000_000);
  assert.deepEqual(BUNDLE.imports, []);
});

test("T2: all 57 HTTP cases", async (t) => {
  assert.equal(CASES.length, 57);
  let compared = 0;
  for (const item of CASES) {
    await t.test(item.name, async () => {
      assert.deepEqual(await read(await worker.fetch(requestFor(item))), item.expected);
      compared += 1;
    });
  }
  assert.equal(compared, 57);
});

test("refusals beyond the frozen cases", async (t) => {
  const old = { jsonrpc: "2.0", id: "t-1", method: "tools/list" };
  const claim = (key, value) => message("tools/list", { _meta: { ...META, [`io.modelcontextprotocol/${key}`]: value } });
  const invalid = error(400, -32600, "Invalid Request", { id: null });
  const params = error(200, -32602, "Invalid params");
  const envelope = error(400, -32602, "Invalid params");
  const unknown = error(404, -32601, "Method not found");
  const mismatch = error(400, -32020, "Header mismatch");
  const cases = {
    "old request without any version": [post(old, { "mcp-protocol-version": null }), unsupported("unknown")],
    "old request with its version": [post(old, { "mcp-protocol-version": "2025-06-18" }), unsupported("2025-06-18")],
    "old handshake in the new envelope": [post(message("initialize", { protocolVersion: "PRIVATE" })), unsupported("unknown")],
    "old handshake with the new header": [post({ ...old, method: "initialize", params: { protocolVersion: "2025-11-25" } }),
      unsupported("2025-11-25")],
    "a date with more text": [post(claim("protocolVersion", "2025-11-25 PRIVATE"), { "mcp-protocol-version": null }),
      unsupported("unknown")],
    "a later version": [post(claim("protocolVersion", "2027-01-01"), { "mcp-protocol-version": "2027-01-01" }),
      unsupported("2027-01-01")],
    "envelope with bad content": [post(claim("clientCapabilities", "PRIVATE")), envelope],
    "subscription with a bad filter": [post(message("subscriptions/listen", { notifications: "PRIVATE" })), unknown],
    "subscription to nothing": [post(message("subscriptions/listen", { notifications: {} })), unknown],
    "subscription without its header": [post(message("subscriptions/listen", { notifications: {} }), { "mcp-method": null }),
      mismatch],
    "method of the old protocol": [post(message("ping")), unknown],
    "method with an inherited name": [post(message("constructor")), unknown],
    "name header in a bad encoding": [post(call("pilot_status", {}), { "mcp-name": "=?base64?PRIVATE!?=" }), mismatch],
    "tool name is no text": [post(call({ PRIVATE: 1 }, {})), params],
    "arguments are a list": [post(call("pilot_status", ["PRIVATE"])), params],
    "id is an object": [post(message("tools/list", {}, { PRIVATE: 1 })), invalid],
    "id is a fraction": [post(message("tools/list", {}, 1.5)), invalid],
    "a response": [post({ jsonrpc: "2.0", id: 1, result: { PRIVATE: 1 } }, { "mcp-method": "x" }), invalid],
    "a list of nothing": [post({}, { "mcp-method": "x" }, "[]"), invalid],
    "old notification": [post({ jsonrpc: "2.0", method: "notifications/initialized" }, { "mcp-protocol-version": null }),
      { status: 202, json: null }],
    "several media types": [post(message("tools/list"), { "content-type": "application/json, text/plain" }),
      { status: 415, json: null }],
  };
  for (const [name, [request, expected]] of Object.entries(cases)) {
    await t.test(name, async () => assert.deepEqual(await read(await worker.fetch(request)), expected));
  }
});

test("T3: an endless body stops at the limit", async (t) => {
  for (const [name, headers] of [["no Content-Length", {}], ["false Content-Length", { "content-length": "10" }]]) {
    await t.test(name, async () => {
      let sent = 0;
      let cancelled = false;
      const body = new ReadableStream({
        pull(controller) {
          sent += 1024;
          controller.enqueue(new Uint8Array(1024).fill(32));
          if (sent > 2 ** 20) controller.close(); // so that an adapter without a limit fails instead of hanging
        },
        cancel() {
          cancelled = true;
        },
      });
      const request = post(message("tools/list"), headers, body);
      assert.equal(request.headers.get("content-length"), headers["content-length"] ?? null);
      assert.deepEqual(await read(await worker.fetch(request)), { status: 413, json: null });
      assert.ok(sent > 65536 && sent <= 70000, `${sent} bytes`);
      assert.ok(cancelled);
    });
  }
  await t.test("a small body with a large Content-Length", async () => {
    const { status } = await read(await worker.fetch(post(message("tools/list"), { "content-length": "999999" })));
    assert.equal(status, 200);
  });
  await t.test("a body that breaks off", async () => {
    const body = new ReadableStream({ pull: (controller) => controller.error(new Error("PRIVATE")) });
    const { status } = await read(await worker.fetch(post(message("tools/list"), {}, body)));
    assert.equal(status, 500);
  });
});

test("T4: the official client", async (t) => {
  const sent = [];
  const transport = new StreamableHTTPClientTransport(new URL(`${HOST}/mcp`), {
    fetch: async (url, init) => {
      const request = new Request(url, init);
      sent.push(request.headers.get("mcp-method"));
      return worker.fetch(request);
    },
  });
  const client = new Client({ name: "test", version: "1" }, { versionNegotiation: { mode: "auto" } });
  await client.connect(transport);
  t.after(() => client.close());
  assert.equal(client.getNegotiatedProtocolVersion(), VERSION);
  assert.deepEqual((await client.listTools()).tools, DATA.tools);
  const cases = [...load("../parity_cases.json"), ...load("../parity_cases_a2.json")]
    .filter((item) => item.group === undefined && item.groups === undefined);
  assert.equal(cases.length, 6);
  for (const { tool, arguments: values, expected } of cases) {
    const result = await client.callTool({ name: tool, arguments: values });
    assert.deepEqual(result.content.map(({ type }) => type), ["text"]);
    if (expected.error === undefined) {
      assert.deepEqual(result.structuredContent, expected);
      assert.deepEqual(JSON.parse(result.content[0].text), result.structuredContent);
      assert.notEqual(result.isError, true);
    } else {
      assert.equal(result.isError, true);
      assert.equal(result.content[0].text, expected.error);
      assert.equal(result.structuredContent, undefined);
    }
  }
  assert.deepEqual([...new Set(sent)], ["server/discover", "tools/list", "tools/call"]);
});

test("T5: the Worker does not start with other data", async () => {
  /** Start a copy with this status in its own process and return what it says. */
  const attempt = async (status) => {
    const script = `import(${JSON.stringify(store(await bundle({ ...DATA, status })))})
      .then((module) => console.log(typeof module.default.fetch), (error) => console.log(error.message))`;
    const { status: code, stdout } = spawnSync(process.execPath, [...process.execArgv, "--eval", script], { encoding: "utf8" });
    assert.equal(code, 0);
    return stdout.trim();
  };
  const { synthetic, ...without } = DATA.status;
  const values = [false, null, 0, 1, "true"].map((value) => ({ ...without, synthetic: value }));
  for (const status of [without, ...values]) assert.equal(await attempt(status), "Synthetic data required");
  assert.equal(await attempt({ ...without, synthetic }), "function");
});

/** Replace globals by ones that note every use, and return the notes and a function that puts the globals back. */
function watchGlobals() {
  const used = [];
  const saved = [];
  const replace = (target, name, value) => {
    saved.push([target, name, Object.getOwnPropertyDescriptor(target, name)]);
    Object.defineProperty(target, name, { value, configurable: true, writable: true });
  };
  const noted = (name) => function note() {
    used.push(name);
    throw new Error(`${name} was used`);
  };
  for (const name of ["fetch", "WebSocket", "EventSource", "XMLHttpRequest", "BroadcastChannel", "setTimeout", "setInterval",
    "setImmediate", "Function", "eval"]) replace(globalThis, name, noted(name));
  for (const name of Object.keys(console)) if (typeof console[name] === "function") replace(console, name, noted(`console.${name}`));
  for (const name of ["caches", "localStorage", "sessionStorage", "indexedDB"]) {
    replace(globalThis, name, new Proxy({}, { get: noted(name), set: noted(name) }));
  }
  // As in a Worker. There the schema library of the SDK does not even try to generate code.
  replace(globalThis, "navigator", { userAgent: "Cloudflare-Workers" });
  replace(globalThis, "Request", class extends Request {
    constructor(url, init) {
      super(url, init);
      for (const name of this.headers.keys()) if (!READABLE.includes(name)) used.push(`header ${name} passed on`);
    }
  });
  return {
    used,
    restore() {
      for (const [target, name, descriptor] of saved.reverse()) {
        if (descriptor === undefined) delete target[name];
        else Object.defineProperty(target, name, descriptor);
      }
    },
  };
}

/** A request of which only the method, URL, body and the named headers can be used. */
function watchRequest(request, used) {
  const only = (target, names, label) => new Proxy(target, {
    get(_, key) {
      if (names.includes(key)) return target[key];
      used.push(`${label}.${String(key)}`);
      throw new Error("not permitted");
    },
    ownKeys() {
      used.push(`keys of ${label}`);
      return [];
    },
  });
  const get = (name) => {
    if (!READABLE.includes(name)) used.push(`header ${name} read`);
    return request.headers.get(name);
  };
  return only({ method: request.method, url: request.url, body: request.body, headers: only({ get }, ["get"], "headers") },
    ["method", "url", "body", "headers"], "request");
}

test("T6: only named headers are read, and nothing leaves or stays", async () => {
  const identity = Object.fromEntries(IDENTITY.map((name) => [name, "PRIVATE"]));
  const requests = CASES.map((item) => [requestFor({ ...item, headers: { ...item.headers, ...identity } }), item.expected]);
  const results = createTools(DATA);
  for (const [name, values] of [["pilot_status", {}], ["assess_listing", FLAT], ["rank_listings", { listings: [FLAT] }]]) {
    requests.push([post(call(name, values), { ...identity, cookie: "PRIVATE", authorization: "PRIVATE" }), results.call(name, values)]);
  }
  const { used, restore } = watchGlobals();
  const answers = [];
  try {
    const watched = await start(BUNDLE);
    const outside = new Proxy({}, { get: (_, key) => used.push(`setting ${String(key)}`) });
    for (const [request] of requests) answers.push(await watched.fetch(watchRequest(request, used), outside, outside));
    await new Promise((resolve) => queueMicrotask(resolve));
  } finally {
    restore();
  }
  assert.deepEqual(used, []);
  for (const [index, response] of answers.entries()) {
    const actual = await read(response);
    if (index < CASES.length) assert.deepEqual(actual, requests[index][1]);
    else assert.deepEqual(actual.json.result.structuredContent, requests[index][1]);
  }
  assert.equal(answers.length, 60);
});

test("T7: 1000 calls with 50 rows, 50 at a time", async (t) => {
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
  let correct = 0;
  let highest = 0;
  for (let round = 0; round < 20; round += 1) {
    await Promise.all(batches.map(async (batch, index) => {
      const id = `${round}-${index}`;
      const { status, json } = await read(await worker.fetch(post(call("rank_listings", batch, id))));
      assert.equal(status, 200);
      assert.equal(json.id, id);
      assert.deepEqual(json.result.structuredContent, expected[index]);
      assert.equal(json.result.content[0].text, JSON.stringify(expected[index]));
      correct += 1;
    }));
    highest = Math.max(highest, process.memoryUsage().heapUsed);
  }
  t.diagnostic(`highest heap after a round: ${(highest / 2 ** 20).toFixed(1)} MB`);
  assert.equal(correct, 1000);
});
