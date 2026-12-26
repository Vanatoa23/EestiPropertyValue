// The tests that EPV-014 deferred: foreign origins, unknown fields, exact ties and the text of UNAVAILABLE.
// They run the bundle of the present source in Node. No test opens a port or a connection.
// Run: npm run test:supplement

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import { bundle } from "./build.mjs";

const HOST = "https://pilot.invalid";
const VERSION = "2026-07-28";
const FROZEN = {
  "hosting.template.json": "8aeb7068a0f24efc07fd7c95006ce71b6d9d2abc137fc41682d27faac09c4c27",
  "http_cases_supplement.json": "090acfa0a33821dd4585bd44e9b6f8e5d8e275420e78abd9ade6cbb7a14a566f", // amendment 1
};
const FLAT = { district: "Kesklinn", area_m2: 50, price_eur: 90000 };
const PERMITTED = ["district", "area_m2", "price_eur", "label", "condition", "floor", "year"];

const read = (name) => readFileSync(new URL(name, import.meta.url));
const CASES = JSON.parse(read("http_cases_supplement.json"));
const DATA = JSON.parse(read("data.json"));

/** Start a bundle, with other data if given. */
async function start(data) {
  const other = {
    name: "other-data",
    setup: (hooks) => hooks.onLoad({ filter: /[\\/]data\.json$/ }, () => ({ contents: JSON.stringify(data), loader: "json" })),
  };
  const bytes = await bundle(data === undefined ? [] : [other]);
  return (await import(`data:text/javascript;base64,${Buffer.from(bytes).toString("base64")}`)).default;
}

const worker = await start();

/** Check what holds for every answer and return its status and JSON, null without a body. */
async function answer(target, { path, method, headers, body }) {
  const response = await target.fetch(new Request(HOST + path, { method, headers, body }));
  const names = [...response.headers.keys()];
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(names.filter((name) => name === "set-cookie" || name.startsWith("access-control-")), []);
  const text = await response.text();
  assert.doesNotMatch(text + JSON.stringify([...response.headers]), /PRIVATE/);
  assert.equal(response.headers.get("content-type"), text === "" ? null : "application/json");
  return { status: response.status, json: text === "" ? null : JSON.parse(text) };
}

/** One call of a tool as a client of this protocol sends it. */
function call(name, values) {
  const _meta = {
    "io.modelcontextprotocol/protocolVersion": VERSION,
    "io.modelcontextprotocol/clientInfo": { name: "test", version: "1" },
    "io.modelcontextprotocol/clientCapabilities": {},
  };
  return {
    path: "/mcp",
    method: "POST",
    headers: {
      "content-type": "application/json",
      accept: "application/json, text/event-stream",
      "mcp-protocol-version": VERSION,
      "mcp-method": "tools/call",
      "mcp-name": name,
    },
    body: JSON.stringify({ jsonrpc: "2.0", id: "s-1", method: "tools/call", params: { name, arguments: values, _meta } }),
  };
}

/** The whole answer of a tool that fails with this one text, in the form of the frozen cases. */
function failure(text) {
  const { expected } = CASES.find(({ name }) => name === "assess, unknown field address");
  assert.deepEqual(expected.json.result.content, [{ type: "text", text: "INVALID_INPUT" }]);
  assert.equal(expected.json.result.isError, true);
  return { status: 200, json: { ...expected.json, result: { ...expected.json.result, content: [{ type: "text", text }] } } };
}

test("the new frozen files are unchanged", () => {
  for (const [name, digest] of Object.entries(FROZEN)) {
    assert.equal(createHash("sha256").update(read(name)).digest("hex"), digest, name);
  }
});

test("T1: all 37 supplement cases", async (t) => {
  const count = (pattern) => CASES.filter(({ name }) => pattern.test(name)).length;
  assert.deepEqual(
    [/^origin /, /^assess, unknown field /, /^rank, unknown field /, /\btie\b/, /^arguments null$/, /^/].map(count),
    [7, 12, 12, 5, 1, 37]);
  let compared = 0;
  for (const item of CASES) {
    await t.test(item.name, async () => {
      assert.deepEqual(await answer(worker, item), item.expected);
      compared += 1;
    });
  }
  assert.equal(compared, 37);
});

/** A small generator with a fixed seed (mulberry32), so that every run has the same names. */
function generator(seed) {
  let state = seed;
  return (limit) => {
    state = (state + 0x6d2b79f5) | 0;
    let value = Math.imul(state ^ (state >>> 15), state | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) % limit;
  };
}

// Names that a listing could really have. They are tried as they are, in addition to the generated ones.
const PLAUSIBLE = `aadress agent age apartment area asking asking_price balcony bathroom bedrooms birthday broker building
  building_year built city comment company contact coordinates county created currency date description description_text email2
  energy_class energy_label firstname flat garage geo heating hind house house_number id isikukood kinnistu kirjeldus kontakt
  korrus lastname latitude link listing_id lng location lon longitude maakler mail map material mobile municipality name number
  omanik owner_name parking parish personal_code phone_number photo photos picture pindala plot portal postal_code postcode
  postindex price_per_m2 region registry rent rooms sauna seller_name size sold source state status street street_address
  telefon telephone text title toad town type unit user website zip constructor toString hasOwnProperty`.split(/\s+/);

function unknownNames() {
  const next = generator(20261226);
  const pick = (list) => list[next(list.length)];
  const letters = [..."abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"];
  const others = [..." .$/:äõöüšžßøЖλ中🏠\u0000\u200b\u0301\"\\"];
  const forms = [
    () => Array.from({ length: 1 + next(24) }, () => pick(letters)).join(""),
    () => Array.from({ length: 1 + next(12) }, () => pick([...letters.slice(0, 26), ...others])).join(""),
    () => pick(PLAUSIBLE) + pick(["_", "-", "", "."]) + pick(PLAUSIBLE),
    () => { // one change to a permitted name
      const name = [...pick(PERMITTED)];
      const at = next(name.length);
      const changed = pick([[name[at].toUpperCase()], [], [name[at], name[at]], [name[at], pick(letters)], [name[at], pick(others)]]);
      return [...name.slice(0, at), ...changed, ...name.slice(at + 1)].join("");
    },
  ];
  const known = new Set([...PERMITTED, ...PLAUSIBLE, "__proto__"]);
  for (const { name } of CASES) if (name.includes("unknown field ")) known.add(name.split("unknown field ")[1]);
  const names = [];
  while (names.length < 200) {
    const name = forms[names.length % forms.length]();
    if (!known.has(name)) names.push(name);
    known.add(name);
  }
  return names;
}

test("exact ties beyond the frozen cases keep the order of the input", async () => {
  const next = generator(20261227);
  const highest = (band) => Math.round(Number(band.split("-")[1].replace(",", ".")) * 100);
  const lowest = (band) => Number(band.split("-")[0]) * 100;
  const groups = DATA.rows.filter(({ status, count, median }) => status === "available" && count >= 20 && median !== null);
  const divisor = (a, b) => (b === 0n ? a : divisor(b, a % b));
  /** A random size in a random group, in hundredths of m², with the median of the group times this size. */
  const flat = () => {
    const { district, band, median } = groups[next(groups.length)];
    const area = lowest(band) + next(highest(band) - lowest(band) + 1);
    const usual = BigInt(median.replace(".", "")) * BigInt(area);
    return { district, area_m2: `${Math.floor(area / 100)}.${String(area % 100).padStart(2, "0")}`, usual };
  };
  const wrong = [];
  let pairs = 0;
  while (pairs < 200) {
    const flats = [flat(), flat()];
    const common = divisor(flats[0].usual, flats[1].usual);
    const smallest = flats.map(({ usual }) => usual / common); // the smallest whole prices with exactly the same ratio
    const factor = 1n + 200000n / (smallest[0] < smallest[1] ? smallest[0] : smallest[1]);
    const listings = flats.map(({ district, area_m2 }, index) =>
      ({ district, area_m2, price_eur: Number(smallest[index] * factor), label: `A${index}` }));
    if (listings.some(({ price_eur: price }) => price > 100_000_000) || smallest[0] === smallest[1]) continue;
    pairs += 1;
    for (const order of [listings, listings.toReversed()]) {
      const { json } = await answer(worker, call("rank_listings", { listings: order }));
      const labels = json.result.structuredContent.matches.map(({ label }) => label);
      if (labels.join() !== order.map(({ label }) => label).join()) wrong.push(order);
    }
  }
  assert.deepEqual(wrong, []);
});

test("T2: unknown field names, each alone in an otherwise valid listing", async (t) => {
  const generated = unknownNames();
  assert.equal(new Set(generated).size, 200);
  const names = [...generated, ...PLAUSIBLE];
  t.diagnostic(`${generated.length} generated and ${PLAUSIBLE.length} plausible names`);
  const requests = (listing) => [call("assess_listing", listing), call("rank_listings", { listings: [FLAT, listing] })];
  for (const request of requests(FLAT)) { // without such a field the same calls succeed
    assert.equal((await answer(worker, request)).json.result.isError, undefined);
  }
  const wrong = [];
  let compared = 0;
  for (const name of names) {
    for (const request of requests({ ...FLAT, [name]: "PRIVATE" })) {
      assert.ok(request.body.includes(`${JSON.stringify(name)}:"PRIVATE"`));
      try {
        assert.deepEqual(await answer(worker, request), failure("INVALID_INPUT"));
      } catch {
        wrong.push(`${request.headers["mcp-name"]} ${JSON.stringify(name)}`);
      }
      compared += 1;
    }
  }
  assert.deepEqual(wrong, []);
  assert.equal(compared, 2 * names.length);
});

test("T3: a defect of the data gives the one text UNAVAILABLE", async () => {
  const defect = await start({ ...DATA, rows: DATA.rows.map((row) => ({ ...row, median: "PRIVATE" })) });
  const listing = { ...FLAT, label: "A1" };
  for (const request of [call("assess_listing", listing), call("rank_listings", { listings: [listing, FLAT] })]) {
    assert.equal((await answer(worker, request)).json.result.isError, undefined); // the request itself is valid
    assert.deepEqual(await answer(defect, request), failure("UNAVAILABLE"));
  }
});
