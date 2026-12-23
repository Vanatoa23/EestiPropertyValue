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
