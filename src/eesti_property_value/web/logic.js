"use strict";
// Exact integer arithmetic only: areas in hundredths of m², prices in cents.
const EPV = {
  toHundredths(text) {
    const match = /^([0-9]{1,6})(?:[.,]([0-9]{1,2}))?$/.exec(text);
    return match ? Number(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0")) : null;
  },

  parseArea(text) {
    const trimmed = text.trim();
    if (!trimmed) return { error: "Enter an area in square metres." };
    const value = EPV.toHundredths(trimmed);
    if (value === null) return { error: "Use a number with at most two decimals, for example 48,5." };
    if (value < 1000 || value > 24999) return { error: "The statistics cover areas from 10 to 249,99 m²." };
    return { value };
  },

  bandIndex(bands, area) {
    return bands.findIndex(
      (band) => area >= EPV.toHundredths(band.lower) && area <= EPV.toHundredths(band.upper)
    );
  },

  // Formats an exact decimal string the Estonian way, optionally rounded half up to whole units.
  format(text, whole = false) {
    let [units, decimals = ""] = String(text).split(".");
    if (whole && decimals) {
      if (decimals[0] >= "5") units = String(BigInt(units) + 1n);
      decimals = "";
    }
    const grouped = units.replace(/\B(?=(\d{3})+$)/g, "\u00a0");
    return decimals ? `${grouped},${decimals}` : grouped;
  },

  // Median times area, rounded half up to the nearest 1000 euros.
  illustration(median, area) {
    const product = BigInt(EPV.toHundredths(median)) * BigInt(area);
    return String(((product + 5000000n) / 10000000n) * 1000n);
  },

  // Checks the whole data file, so that nothing is shown when any part of it is missing or malformed.
  isComplete(data) {
    const text = (value) => typeof value === "string" && value.length > 0;
    const amount = (value) => typeof value === "string" && /^[0-9]{1,6}\.[0-9]{2}$/.test(value);
    const list = (value, length, check) => Array.isArray(value) && value.length === length && value.every(check);
    const tierOf = (count) => (count >= 50 ? "descriptive" : count >= 20 ? "limited" : "sparse");
    const cell = (item) => {
      if (!item || !text(item.message)) return false;
      const values = [item.median, item.mean, item.sd];
      if (item.count !== null && !(Number.isSafeInteger(item.count) && item.count >= 0)) return false;
      if (item.tier === "withheld") return values.every((value) => value === null);
      return item.count >= 5 && item.tier === tierOf(item.count) && values.every(amount);
    };
    return Boolean(data) && typeof data === "object" && data.schema === 1 && typeof data.synthetic === "boolean" &&
      text(data.attribution) && /^[0-9a-f]{64}$/.test(data.fingerprint) && text(data.extracted) &&
      /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(data.extracted) && !Number.isNaN(Date.parse(data.extracted)) &&
      new Date(data.extracted).toISOString() === data.extracted.replace("Z", ".000Z") &&
      list(data.districts, 8, (item) => item && text(item.code) && text(item.name)) &&
      list(data.bands, 5, (item) => item && amount(item.lower) && amount(item.upper)) &&
      data.bands[0].lower === "10.00" && data.bands[4].upper === "249.99" &&
      data.bands.every((item, index) => EPV.toHundredths(item.lower) < EPV.toHundredths(item.upper) &&
        (index === 0 || EPV.toHundredths(item.lower) === EPV.toHundredths(data.bands[index - 1].upper) + 1)) &&
      list(data.quarters, 32, (item, index) => item === `${2018 + Math.floor(index / 4)}Q${(index % 4) + 1}`) &&
      list(data.cells, 8, (bands) => list(bands, 5, (quarters) => list(quarters, 32, cell)));
  },

  // A line may only join neighbouring quarters that both have a price.
  runs(cells) {
    const runs = [];
    cells.forEach((cell, index) => {
      if (cell.median === null) return;
      const last = runs[runs.length - 1];
      if (last && last[last.length - 1] === index - 1) last.push(index);
      else runs.push([index]);
    });
    return runs;
  },

  // Whole euros only, so that axis labels stay short and exact.
  niceStep(maximum, count) {
    const rough = Math.max(1, maximum / count);
    const power = 10 ** Math.floor(Math.log10(rough));
    return [1, 2, 5, 10].map((n) => n * power).find((step) => step >= rough);
  },
};
if (typeof module !== "undefined") module.exports = EPV;
