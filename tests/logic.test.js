"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const EPV = require("../src/eesti_property_value/web/logic.js");

const BANDS = [["10.00", "29.99"], ["30.00", "40.99"], ["41.00", "54.99"], ["55.00", "69.99"], ["70.00", "249.99"]]
  .map(([lower, upper]) => ({ lower, upper }));

test("both ends of every size band", () => {
  const cases = { 10: 0, "29,99": 0, 30: 1, "40.99": 1, 41: 2, "54,99": 2, 55: 3, "69.99": 3, 70: 4, "249,99": 4 };
  for (const [text, band] of Object.entries(cases)) assert.equal(EPV.bandIndex(BANDS, EPV.parseArea(text).value), band, text);
});

test("unusable areas are refused, not rounded", () => {
  for (const text of ["", " ", "9,99", "250", "29,995", "-50", "+50", "1e2", "NaN", "50m2", "1 000", "٥٠", ",5", "5.", "1.0.0"]) {
    assert.ok(EPV.parseArea(text).error, text);
    assert.equal(EPV.parseArea(text).value, undefined, text);
  }
  assert.equal(EPV.parseArea(" 48,5 ").value, 4850);
});

test("Estonian number style", () => {
  assert.equal(EPV.format("2511.69"), "2\u00a0511,69");
  assert.equal(EPV.format("2511.50", true), "2\u00a0512");
  assert.equal(EPV.format("2511.49", true), "2\u00a0511");
  assert.equal(EPV.format("999.99", true), "1\u00a0000");
  assert.equal(EPV.format(1234567), "1\u00a0234\u00a0567");
  assert.equal(EPV.format(0), "0");
});

test("illustration is exact and rounds half up to 1000 euros", () => {
  assert.equal(EPV.illustration("2000.00", 5000), "100000");
  assert.equal(EPV.illustration("1250.00", 1000), "13000"); // 12 500
  assert.equal(EPV.illustration("1249.99", 1000), "12000"); // 12 499.90
});

test("lines never bridge a quarter without a price", () => {
  const cells = ["1", "2", null, "3", null, "4", "5"].map((median) => ({ median }));
  assert.deepEqual(EPV.runs(cells), [[0, 1], [3], [5, 6]]);
});

function completeData() {
  const hidden = { tier: "withheld", message: "Hidden.", count: 3, median: null, mean: null, sd: null };
  const shown = { tier: "sparse", message: "Few.", count: 5, median: "2000.00", mean: "2100.00", sd: "0.00" };
  const quarters = Array.from({ length: 32 }, (_, index) => `${2018 + Math.floor(index / 4)}Q${(index % 4) + 1}`);
  return {
    schema: 1, synthetic: true, attribution: "Source", extracted: "2000-01-01T00:00:00Z", fingerprint: "a".repeat(64),
    districts: Array.from({ length: 8 }, (_, index) => ({ code: String(index), name: `District ${index}` })),
    bands: BANDS,
    quarters,
    cells: Array.from({ length: 8 }, () => BANDS.map(() => quarters.map((_, index) => ({ ...(index % 2 ? shown : hidden) })))),
  };
}

test("only a complete data file is accepted", () => {
  assert.equal(EPV.isComplete(completeData()), true);
  for (const value of [undefined, null, 1, "x", {}, { schema: 1 }]) assert.equal(EPV.isComplete(value), false);
  for (const key of Object.keys(completeData())) {
    const data = completeData();
    delete data[key];
    assert.equal(EPV.isComplete(data), false, `without ${key}`);
  }
  const damage = {
    "last district missing": (data) => data.cells.pop(),
    "one quarter missing": (data) => data.cells[7][4].pop(),
    "synthetic is text": (data) => { data.synthetic = "false"; },
    "price on a withheld cell": (data) => { data.cells[7][4][0].median = "1.00"; },
    "price below five sales": (data) => { data.cells[7][4][1].count = 4; },
    "wrong tier": (data) => { data.cells[7][4][1].tier = "descriptive"; },
    "missing price": (data) => { data.cells[7][4][1].median = null; },
    "number instead of text": (data) => { data.cells[7][4][1].mean = 2100; },
    "wrong quarter label": (data) => { data.quarters[31] = "2025Q3"; },
    "gap between size bands": (data) => { data.bands = data.bands.map((band, index) => (index === 2 ? { ...band, lower: "51.00" } : band)); },
    "impossible date": (data) => { data.extracted = "2026-04-31T12:00:00Z"; },
    "empty cell": (data) => { data.cells[7][4][1] = null; },
  };
  for (const [name, change] of Object.entries(damage)) {
    const data = completeData();
    change(data);
    assert.equal(EPV.isComplete(data), false, name);
  }
});

test("axis steps are whole euros even for very low prices", () => {
  assert.equal(EPV.niceStep(0.63, 4), 1);
  assert.equal(EPV.niceStep(4.2, 4), 2);
  assert.equal(EPV.niceStep(2100, 4), 1000);
});

test("the largest amount the importer accepts can be shown", () => {
  assert.equal(EPV.illustration("999999.99", 24999), "249990000");
  assert.equal(EPV.illustration("100000.00", 1000), "1000000");
});
