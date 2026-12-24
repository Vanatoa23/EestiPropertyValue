"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const EPV = require("../src/eesti_property_value/web/logic.js");

const BANDS = [
  { lower: "10.00", upper: "29.99" },
  { lower: "30.00", upper: "40.99" },
  { lower: "41.00", upper: "54.99" },
  { lower: "55.00", upper: "69.99" },
  { lower: "70.00", upper: "249.99" },
];

function validData() {
  const names = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"];
  const districts = names.map((name, i) => ({ code: "000" + (i + 1), name }));
  const quarters = [];
  for (let year = 2018; year <= 2025; year++) {
    for (let q = 1; q <= 4; q++) quarters.push(year + "Q" + q);
  }
  const cells = [];
  for (let d = 0; d < 8; d++) {
    const byBand = [];
    for (let b = 0; b < 5; b++) {
      const byQuarter = [];
      for (let q = 0; q < 32; q++) {
        byQuarter.push({ status: "available", tier: "descriptive", count: 80, median: "1422.00", mean: "1433.50", sd: "100.25" });
      }
      byBand.push(byQuarter);
    }
    cells.push(byBand);
  }
  return {
    schema: 1,
    synthetic: true,
    attribution: "Invented attribution",
    endpoint: "https://example.invalid/api",
    extracted_from_utc: "2025-01-01T00:00:00Z",
    extracted_to_utc: "2025-12-31T23:59:59Z",
    snapshot_sha256: "0123456789abcdef".repeat(4),
    note: "Invented note",
    population: "Invented population",
    limits: "Invented limits",
    messages: {
      suppressed: "Invented suppressed",
      no_transactions: "Invented no transactions",
      missing: "Invented missing",
      sparse: "Invented sparse",
      limited: "Invented limited",
      descriptive: "Invented descriptive",
    },
    districts,
    bands: BANDS.map((band) => ({ lower: band.lower, upper: band.upper })),
    quarters,
    cells,
  };
}

const broken = (change) => {
  const data = validData();
  change(data);
  return data;
};

test("toHundredths converts valid text and rejects the rest", () => {
  assert.equal(EPV.toHundredths("48,5"), 4850);
  assert.equal(EPV.toHundredths("48.50"), 4850);
  assert.equal(EPV.toHundredths("48"), 4800);
  assert.equal(EPV.toHundredths("10.00"), 1000);
  assert.equal(EPV.toHundredths("249,99"), 24999);
  assert.equal(EPV.toHundredths("0".repeat(40) + "48,5"), 4850);
  assert.equal(EPV.toHundredths(""), null);
  assert.equal(EPV.toHundredths("abc"), null);
  assert.equal(EPV.toHundredths("-5"), null);
  assert.equal(EPV.toHundredths("+5"), null);
  assert.equal(EPV.toHundredths("1e2"), null);
  assert.equal(EPV.toHundredths("48,555"), null);
  assert.equal(EPV.toHundredths("4 8"), null);
  assert.equal(EPV.toHundredths("48."), null);
  assert.equal(EPV.toHundredths(",5"), null);
  assert.equal(EPV.toHundredths("9".repeat(20)), null);
  assert.equal(EPV.toHundredths("1" + "0".repeat(30)), null);
});

test("parseArea accepts the range and refuses the rest without rounding", () => {
  assert.deepEqual(EPV.parseArea("48,5"), { value: 4850 });
  assert.deepEqual(EPV.parseArea("48.50"), { value: 4850 });
  assert.deepEqual(EPV.parseArea("  48,5  "), { value: 4850 });
  assert.deepEqual(EPV.parseArea("10"), { value: 1000 });
  assert.deepEqual(EPV.parseArea("10.00"), { value: 1000 });
  assert.deepEqual(EPV.parseArea("249,99"), { value: 24999 });
  assert.deepEqual(EPV.parseArea(""), { error: "Enter an area in square metres, for example 48,5." });
  assert.deepEqual(EPV.parseArea("   "), { error: "Enter an area in square metres, for example 48,5." });
  for (const outside of ["9", "9,99", "250", "0"]) {
    const result = EPV.parseArea(outside);
    assert.ok(!("value" in result) && typeof result.error === "string" && result.error.length > 0, outside);
  }
  assert.ok(EPV.parseArea("250").error.includes("10") && EPV.parseArea("250").error.includes("249,99"));
  for (const unusable of ["abc", "-5", "1e2", "48,555", "249,995"]) {
    const result = EPV.parseArea(unusable);
    assert.ok(!("value" in result) && typeof result.error === "string" && result.error.length > 0, unusable);
  }
});

test("bandIndex finds the band or returns -1", () => {
  assert.equal(EPV.bandIndex(BANDS, 1000), 0);
  assert.equal(EPV.bandIndex(BANDS, 2999), 0);
  assert.equal(EPV.bandIndex(BANDS, 3000), 1);
  assert.equal(EPV.bandIndex(BANDS, 4850), 2);
  assert.equal(EPV.bandIndex(BANDS, 24999), 4);
  assert.equal(EPV.bandIndex(BANDS, 999), -1);
  assert.equal(EPV.bandIndex(BANDS, 25000), -1);
});

test("format uses no-break spaces and a decimal comma", () => {
  assert.equal(EPV.format("1422.00"), "1\u00a0422,00");
  assert.equal(EPV.format(1000000), "1\u00a0000\u00a0000");
  assert.equal(EPV.format("48.50"), "48,50");
  assert.equal(EPV.format("0.01"), "0,01");
  assert.equal(EPV.format("999999.99"), "999\u00a0999,99");
  assert.equal(EPV.format("69000"), "69\u00a0000");
});

test("illustration multiplies exactly and rounds half up to 1000 EUR", () => {
  assert.equal(EPV.illustration("1422.00", 4850), "69000");
  assert.equal(EPV.illustration("1451.00", 4850), "70000");
  assert.equal(EPV.illustration("500.00", 100), "1000");
  assert.equal(EPV.illustration("1500.00", 100), "2000");
  assert.equal(EPV.format(EPV.illustration("1422.00", 4850)), "69\u00a0000");
});

test("bandText, quarterText and timeText", () => {
  assert.equal(EPV.bandText({ lower: "41.00", upper: "54.99" }), "41,00 to 54,99 m\u00b2");
  assert.equal(EPV.quarterText("2025Q4"), "2025 Q4");
  assert.equal(EPV.quarterText("2018Q1"), "2018 Q1");
  assert.equal(EPV.timeText("2000-01-01T00:00:00Z"), "2000-01-01 00:00 UTC");
});

test("ageInDays floors whole days", () => {
  const end = "2000-01-01T00:00:00Z";
  const base = Date.parse(end);
  assert.equal(EPV.ageInDays(end, base), 0);
  assert.equal(EPV.ageInDays(end, base + 3 * 86400000), 3);
  assert.equal(EPV.ageInDays(end, base + 3 * 86400000 - 1), 2);
  assert.equal(EPV.ageInDays(end, base + 86400000 / 2), 0);
});

test("isComplete accepts the valid object and never throws", () => {
  assert.equal(EPV.isComplete(validData()), true);
  for (const bad of [null, undefined, 0, 42, "text", [], true, {}]) {
    assert.equal(EPV.isComplete(bad), false);
  }
});

test("isComplete rejects one damage per rule", () => {
  const cases = [
    (d) => { d.schema = 2; },
    (d) => { d.synthetic = "yes"; },
    (d) => { d.attribution = ""; },
    (d) => { delete d.endpoint; },
    (d) => { d.note = 5; },
    (d) => { d.population = ""; },
    (d) => { d.limits = null; },
    (d) => { d.snapshot_sha256 = "A".repeat(64); },
    (d) => { d.snapshot_sha256 = "a".repeat(63); },
    (d) => { d.extracted_from_utc = "2025-13-01T00:00:00Z"; },
    (d) => { d.extracted_to_utc = "2025-02-30T00:00:00Z"; },
    (d) => { d.extracted_from_utc = "2025-01-01 00:00:00Z"; },
    (d) => { d.extracted_to_utc = "2024-12-31T00:00:00Z"; },
    (d) => { d.messages = null; },
    (d) => { delete d.messages.sparse; },
    (d) => { d.messages.limited = ""; },
    (d) => { d.districts.pop(); },
    (d) => { delete d.districts[3]; },
    (d) => { d.districts[1].code = d.districts[0].code; },
    (d) => { d.districts[0].code = "12"; },
    (d) => { d.districts[0].name = ""; },
    (d) => { d.bands.pop(); },
    (d) => { d.bands[0].lower = "10.01"; },
    (d) => { d.bands[4].upper = "249.98"; },
    (d) => { d.bands[0] = { lower: "30.00", upper: "29.99" }; },
    (d) => { d.bands[1].lower = "30.01"; },
    (d) => { d.bands[2].lower = "41.0"; },
    (d) => { d.quarters.pop(); },
    (d) => { d.quarters[0] = "2018Q2"; },
    (d) => { d.cells.pop(); },
    (d) => { d.cells[0].pop(); },
    (d) => { d.cells[0][0].pop(); },
    (d) => { delete d.cells[0][0][5]; },
    (d) => { d.cells[1][2][3] = null; },
    (d) => { const c = d.cells[0][0][0]; c.count = 4; },
    (d) => { const c = d.cells[0][0][0]; c.count = 1000001; },
    (d) => { const c = d.cells[0][0][0]; c.count = 80.5; },
    (d) => { const c = d.cells[0][0][0]; c.tier = "sparse"; },
    (d) => { const c = d.cells[0][0][0]; c.median = "0.00"; },
    (d) => { const c = d.cells[0][0][0]; c.median = "1000000.00"; },
    (d) => { const c = d.cells[0][0][0]; c.sd = "100.2"; },
    (d) => { const c = d.cells[0][0][0]; c.mean = null; },
    (d) => { const c = d.cells[0][0][0]; c.status = "suppressed"; },
    (d) => { const c = d.cells[0][0][0]; c.status = "no_transactions"; c.count = 80; },
    (d) => { const c = d.cells[0][0][0]; c.status = "missing"; c.count = 0; },
    (d) => { const c = d.cells[0][0][0]; c.status = "unknown"; },
  ];
  for (const change of cases) {
    assert.equal(EPV.isComplete(broken(change)), false);
  }
});

test("isComplete cell status rules", () => {
  const withCell = (cell) => broken((d) => { d.cells[0][0][0] = cell; });
  assert.equal(EPV.isComplete(withCell({ status: "suppressed", tier: "withheld", count: 1, median: null, mean: null, sd: null })), true);
  assert.equal(EPV.isComplete(withCell({ status: "suppressed", tier: "withheld", count: 1000000, median: null, mean: null, sd: null })), true);
  assert.equal(EPV.isComplete(withCell({ status: "suppressed", tier: "withheld", count: 0, median: null, mean: null, sd: null })), false);
  assert.equal(EPV.isComplete(withCell({ status: "suppressed", tier: "withheld", count: 1000001, median: null, mean: null, sd: null })), false);
  assert.equal(EPV.isComplete(withCell({ status: "suppressed", tier: "descriptive", count: 5, median: null, mean: null, sd: null })), false);
  assert.equal(EPV.isComplete(withCell({ status: "suppressed", tier: "withheld", count: 5, median: "100.00", mean: null, sd: null })), false);
  assert.equal(EPV.isComplete(withCell({ status: "no_transactions", tier: "withheld", count: 0, median: null, mean: null, sd: null })), true);
  assert.equal(EPV.isComplete(withCell({ status: "no_transactions", tier: "withheld", count: null, median: null, mean: null, sd: null })), false);
  assert.equal(EPV.isComplete(withCell({ status: "missing", tier: "withheld", count: null, median: null, mean: null, sd: null })), true);
  assert.equal(EPV.isComplete(withCell({ status: "missing", tier: "withheld", count: null, median: "1.00", mean: null, sd: null })), false);
  assert.equal(EPV.isComplete(withCell({ status: "available", tier: "sparse", count: 5, median: "1.00", mean: "1.00", sd: "0.00" })), true);
  assert.equal(EPV.isComplete(withCell({ status: "available", tier: "limited", count: 20, median: "999999.99", mean: "999999.99", sd: "999999.99" })), true);
  assert.equal(EPV.isComplete(withCell({ status: "available", tier: "limited", count: 19, median: "1.00", mean: "1.00", sd: "0.00" })), false);
});

test("runs joins only neighbouring cells with a median and never crosses a gap", () => {
  const cells = [];
  for (let i = 0; i < 6; i++) cells.push({ median: null });
  cells[0].median = "1.00";
  cells[1].median = "1.00";
  cells[3].median = "1.00";
  cells[4].median = "1.00";
  assert.deepEqual(EPV.runs(cells), [[0, 1], [3, 4]]);
  const withHole = [{ median: "1.00" }, , { median: "1.00" }];
  assert.deepEqual(EPV.runs(withHole), [[0], [2]]);
  assert.deepEqual(EPV.runs([{ median: null }, { median: null }]), []);
});

test("scale gives 3 to 6 nice steps from zero", () => {
  assert.deepEqual(EPV.scale(0.01), { top: 0.01, step: 0.002 });
  assert.deepEqual(EPV.scale(999999.99), { top: 1000000, step: 200000 });
  assert.deepEqual(EPV.scale(100), { top: 100, step: 20 });
  for (const highest of [0.01, 1, 47.5, 100, 250, 1422, 999999.99]) {
    const { top, step } = EPV.scale(highest);
    assert.ok(top >= highest, highest);
    const steps = top / step;
    assert.ok(steps >= 3 && steps <= 6 && Math.abs(steps - Math.round(steps)) < 1e-9, highest);
    const scaled = step / 10 ** Math.floor(Math.log10(step));
    assert.ok(Math.abs(scaled - 1) < 1e-9 || Math.abs(scaled - 2) < 1e-9 || Math.abs(scaled - 5) < 1e-9, highest);
  }
});
