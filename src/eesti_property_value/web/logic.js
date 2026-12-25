"use strict";
const EPV = {
  toHundredths(text) {
    if (typeof text !== "string") return null;
    const match = /^([0-9]+)(?:[.,]([0-9]{1,2}))?$/.exec(text);
    if (!match) return null;
    const units = match[1].replace(/^0+/, "") || "0";
    if (units.length > 13) return null;
    const cents = match[2] === undefined ? "00" : match[2] + "0".repeat(2 - match[2].length);
    return Number(units) * 100 + Number(cents);
  },

  parseArea(text) {
    if (typeof text !== "string") return { error: "Use a number with at most two decimals, for example 48,5." };
    const cleaned = text.trim();
    if (cleaned === "") return { error: "Enter an area in square metres, for example 48,5." };
    const value = EPV.toHundredths(cleaned);
    if (value === null) return { error: "Use a number with at most two decimals, for example 48,5." };
    if (value < 1000 || value > 24999) return { error: "The statistics cover areas from 10 to 249,99 m\u00b2." };
    return { value };
  },

  bandIndex(bands, value) {
    return bands.findIndex((band) => {
      const lower = EPV.toHundredths(band.lower);
      const upper = EPV.toHundredths(band.upper);
      return lower !== null && upper !== null && value >= lower && value <= upper;
    });
  },

  format(input) {
    const text = String(input);
    const dot = text.indexOf(".");
    const units = dot === -1 ? text : text.slice(0, dot);
    const decimals = dot === -1 ? "" : text.slice(dot + 1);
    const grouped = units.replace(/\B(?=(\d{3})+$)/g, "\u00a0");
    return decimals === "" ? grouped : grouped + "," + decimals;
  },

  illustration(median, area) {
    const product = BigInt(EPV.toHundredths(median)) * BigInt(area);
    return String(((product + 5000000n) / 10000000n) * 1000n);
  },

  bandText(band) {
    return EPV.format(band.lower) + " to " + EPV.format(band.upper) + " m\u00b2";
  },

  quarterText(text) {
    return text.replace("Q", " Q");
  },

  timeText(text) {
    return text.slice(0, 16).replace("T", " ") + " UTC";
  },

  ageInDays(end, now) {
    return Math.floor((now - Date.parse(end)) / 86400000);
  },

  isComplete(data) {
    try {
      const text = (value) => typeof value === "string" && value.length > 0;
      const twoDec = (value) => typeof value === "string" && /^[0-9]+\.[0-9]{2}$/.test(value);
      const cents = (value) => (twoDec(value) ? EPV.toHundredths(value) : null);
      const time = (value) => {
        if (typeof value !== "string" || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/.test(value)) return null;
        const ms = Date.parse(value);
        if (!Number.isFinite(ms) || new Date(ms).toISOString() !== value.slice(0, -1) + ".000Z") return null;
        return ms;
      };
      if (!data || typeof data !== "object" || Array.isArray(data)) return false;
      if (data.schema !== 1 || typeof data.synthetic !== "boolean") return false;
      if (!text(data.attribution) || !text(data.endpoint) || !text(data.note) || !text(data.population) || !text(data.limits)) return false;
      if (!text(data.snapshot_sha256) || !/^[0-9a-f]{64}$/.test(data.snapshot_sha256)) return false;
      const from = time(data.extracted_from_utc);
      const to = time(data.extracted_to_utc);
      if (from === null || to === null || from > to) return false;
      const messages = data.messages;
      if (!messages || typeof messages !== "object" || Array.isArray(messages)) return false;
      const keys = ["suppressed", "no_transactions", "missing", "sparse", "limited", "descriptive"];
      if (!keys.every((key) => text(messages[key]))) return false;
      if (!Array.isArray(data.districts) || data.districts.length !== 8) return false;
      const codes = new Set();
      for (const district of data.districts) {
        if (!district || typeof district !== "object" || typeof district.code !== "string" || !/^[0-9]{4}$/.test(district.code)) return false;
        if (!text(district.name) || codes.has(district.code)) return false;
        codes.add(district.code);
      }
      const bands = data.bands;
      if (!Array.isArray(bands) || bands.length !== 5) return false;
      let previousUpper = null;
      for (let i = 0; i < 5; i++) {
        const band = bands[i];
        if (!band || typeof band !== "object" || !twoDec(band.lower) || !twoDec(band.upper)) return false;
        const lower = EPV.toHundredths(band.lower);
        const upper = EPV.toHundredths(band.upper);
        if (lower >= upper) return false;
        if (i === 0 && band.lower !== "10.00") return false;
        if (i === 4 && band.upper !== "249.99") return false;
        if (previousUpper !== null && lower !== previousUpper + 1) return false;
        previousUpper = upper;
      }
      const quarters = data.quarters;
      if (!Array.isArray(quarters) || quarters.length !== 32) return false;
      for (let i = 0; i < 32; i++) {
        if (quarters[i] !== 2018 + Math.floor(i / 4) + "Q" + ((i % 4) + 1)) return false;
      }
      if (!Array.isArray(data.cells) || data.cells.length !== 8) return false;
      const tierOf = (count) => (count >= 50 ? "descriptive" : count >= 20 ? "limited" : "sparse");
      for (const byBand of data.cells) {
        if (!Array.isArray(byBand) || byBand.length !== 5) return false;
        for (const byQuarter of byBand) {
          if (!Array.isArray(byQuarter) || byQuarter.length !== 32) return false;
          for (const cell of byQuarter) {
            if (!cell || typeof cell !== "object") return false;
            const withheld = cell.tier === "withheld" && cell.median === null && cell.mean === null && cell.sd === null;
            if (cell.status === "available") {
              if (!Number.isInteger(cell.count) || cell.count < 5 || cell.count > 1000000) return false;
              if (cell.tier !== tierOf(cell.count)) return false;
              const median = cents(cell.median);
              const mean = cents(cell.mean);
              const sd = cents(cell.sd);
              if (median === null || mean === null || sd === null) return false;
              if (median <= 0 || mean <= 0 || sd < 0) return false;
              if (median >= 100000000 || mean >= 100000000 || sd >= 100000000) return false;
            } else if (cell.status === "suppressed") {
              if (!Number.isInteger(cell.count) || cell.count < 1 || cell.count > 1000000) return false;
              if (!withheld) return false;
            } else if (cell.status === "no_transactions") {
              if (cell.count !== 0 || !withheld) return false;
            } else if (cell.status === "missing") {
              if (cell.count !== null || !withheld) return false;
            } else {
              return false;
            }
          }
        }
      }
      return true;
    } catch (error) {
      return false;
    }
  },

  runs(cells) {
    const result = [];
    for (let i = 0; i < cells.length; i++) {
      const cell = cells[i];
      if (!cell || cell.median === null || cell.median === undefined) continue;
      const last = result[result.length - 1];
      if (last !== undefined && last[last.length - 1] === i - 1) last.push(i);
      else result.push([i]);
    }
    return result;
  },

  scale(highest) {
    const target = Math.round(Number(highest) * 10000);
    let best = null;
    for (let e = -4; e <= 12; e++) {
      const base = 10 ** (e + 4);
      for (const m of [1, 2, 5]) {
        const step = m * base;
        const count = Math.floor(target / step) + (target % step === 0 ? 0 : 1);
        if (count >= 3 && count <= 6 && (best === null || step < best.step)) best = { step, count };
      }
    }
    if (best === null) return { top: 0.0006, step: 0.0001 };
    return { top: (best.count * best.step) / 10000, step: best.step / 10000 };
  },
};
if (typeof module !== "undefined") module.exports = EPV;
