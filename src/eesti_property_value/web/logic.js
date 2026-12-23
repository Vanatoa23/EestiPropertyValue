"use strict";
// Exact integer arithmetic only: areas in hundredths of m², prices in cents.
const EPV = {
  toHundredths(text) {
    const match = /^([0-9]{1,9})(?:[.,]([0-9]{1,2}))?$/.exec(text);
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

  niceStep(maximum, count) {
    const rough = maximum / count;
    const power = 10 ** Math.floor(Math.log10(rough));
    return [1, 2, 5, 10].map((n) => n * power).find((step) => step >= rough);
  },
};
if (typeof module !== "undefined") module.exports = EPV;
