"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const UI = require("../src/eesti_property_value/web/ui_logic.js");

const N = "\u00a0";

test("numbers get a no-break space for thousands and a decimal comma", () => {
  assert.equal(UI.number("1800.00"), `1${N}800,00`);
  assert.equal(UI.number(100000000), `100${N}000${N}000`);
  assert.equal(UI.number("0.900"), "0,900");
  assert.equal(UI.number("999.99"), "999,99");
  assert.equal(UI.number(0), "0");
  assert.equal(UI.perSquareMetre("8.0000"), `8,0000${N}\u20ac/m\u00b2`);
  assert.equal(UI.band({ lower: "41.00", upper: "54.99" }), `41,00 to 54,99${N}m\u00b2`);
});

test("months and times", () => {
  assert.equal(UI.months({ from: "2025-12", to: "2026-11" }), "December 2025 to November 2026");
  assert.equal(UI.month("2026-01"), "January 2026");
  assert.equal(UI.time("2026-12-02T09:00:01Z"), "2 December 2026, 09:00:01 UTC");
});

test("the difference has its sign in words", () => {
  assert.deepEqual(UI.difference("-10.0"), { figure: `10,0${N}%`, words: "below the group median" });
  assert.deepEqual(UI.difference("51983.3"), { figure: `51${N}983,3${N}%`, words: "above the group median" });
  assert.deepEqual(UI.difference("0.1"), { figure: `0,1${N}%`, words: "above the group median" });
  for (const zero of ["0.0", "-0.0"]) {
    assert.deepEqual(UI.difference(zero), { figure: null, words: "equal to the group median after rounding" });
  }
});

test("grouping keeps the order of the server and drops an empty group", () => {
  const rows = [{ id: 1, ratio: "1.200" }, { id: 2, ratio: null }, { id: 3, ratio: "0.000" }, { id: 4, ratio: null }];
  const groups = UI.groups(rows);
  assert.deepEqual(groups.map((group) => group.title), ["With a ratio (20 or more sales)", "Without a ratio"]);
  assert.deepEqual(groups.map((group) => group.rows.map((row) => row.id)), [[1, 3], [2, 4]]);
  assert.deepEqual(UI.groups([rows[1]]).map((group) => group.title), ["Without a ratio"]);
});

test("each status and tier has its own words", () => {
  const words = [...Object.values(UI.WITHHELD), ...Object.values(UI.EVIDENCE)];
  assert.deepEqual(Object.keys(UI.WITHHELD), ["suppressed", "no_transactions", "missing"]);
  assert.deepEqual(Object.keys(UI.EVIDENCE), ["descriptive", "limited", "sparse"]);
  assert.equal(new Set(words).size, 6);
  assert.equal(UI.sales(null), "none, because the source has no row");
  assert.deepEqual([UI.sales(0), UI.sales(1), UI.sales(1200)], ["0 sales", "1 sale", `1${N}200 sales`]);
  assert.deepEqual([UI.results(1), UI.results(2)], ["1 result", "2 results"]);
  const lines = UI.coverage({ with_ratio: 35, median_only: 1, masked: 2, no_sales: 1, missing: 1 });
  assert.deepEqual(lines.map((line) => line.count), ["35", "1", "2", "1", "1"]);
  assert.match(lines[1].words, /^group with 5 to 19 sales/);
});

test("typed rows are entries, file rows are rows", () => {
  assert.equal(UI.place(2, true), "Entry 1");
  assert.equal(UI.place(501, true), "Entry 500");
  assert.equal(UI.place(2, false), "Row 2");
});

test("a refusal points to its field", () => {
  assert.equal(UI.fieldOf("price_eur must be whole euros."), "price_eur");
  assert.equal(UI.fieldOf("district is not a Tallinn district."), "district");
  assert.equal(UI.fieldOf("the quotes are not usable."), "label");
  assert.deepEqual(["TUNNUS_FORMAT", "PRICE_FORMAT", "BUILDINGS_FORMAT", "TIMEOUT"].map(UI.landFieldOf), ["tunnus", "price", "buildings", null]);
});

test("failures that are not about the input", () => {
  assert.equal(UI.failure({ code: "UNREACHABLE", text: "" }), "The local app is not running. Start it again.");
  assert.equal(UI.failure({ code: "FORBIDDEN_TOKEN", text: "x" }), "Reload this page.");
  assert.equal(UI.failure({ code: "TIMEOUT", text: "the service did not answer." }), "The service did not answer.");
});

test("bars share one scale from zero", () => {
  assert.deepEqual(UI.barWidths("1800.00", "2000.00"), [90, 100]);
  assert.deepEqual(UI.barWidths(75000, "50000.00")[0], 100);
  assert.deepEqual(UI.barWidths("0.00", "0.00"), [0, 0]);
});

test("intended uses, with and without a share", () => {
  assert.equal(UI.uses([]), "not given");
  assert.equal(UI.uses([{ use: "A", share: 70 }, { use: "B", share: null }, { use: "C", share: 0 }]), `A (70${N}%); B (share not given); C (0${N}%)`);
});

test("an unknown fragment keeps the view and shows Apartments on loading", () => {
  const unknown = ["#", "#main", "#unknown", "#toString", "#constructor", "#__proto__", "#LAND", "#land/", "#%zz"];
  for (const current of [undefined, "apartments", "land"]) {
    assert.equal(UI.view("#land", current), "land");
    assert.equal(UI.view("#apartments", current), "apartments");
    assert.equal(UI.view("", current), "apartments");
    for (const hash of unknown) assert.equal(UI.view(hash, current), current ?? "apartments", hash);
  }
});

test("the skip link moves the focus and leaves the address alone", () => {
  const nodes = {};
  const node = (id) => (nodes[id] ??= { calls: [], on: {}, addEventListener(type, act) { this.on[type] = act; },
    scrollIntoView() { this.calls.push("scroll"); }, focus() { this.calls.push("focus"); } });
  const source = fs.readFileSync(path.join(__dirname, "../src/eesti_property_value/web/ui.js"), "utf-8");
  const location = Object.freeze({ hash: "#land" });
  vm.runInNewContext(source, { UI, location, document: { getElementById: node }, fetch: () => new Promise(() => {}) });
  let prevented = 0;
  nodes.skip.on.click({ preventDefault: () => (prevented += 1) }); // works before the data has arrived
  assert.deepEqual([prevented, nodes.main.calls], [1, ["scroll", "focus"]]);
});
