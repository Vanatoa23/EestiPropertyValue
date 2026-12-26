"use strict";
// Words and number formats for ui.js. Nothing here rounds, sorts or calculates a published figure.
const UI = {
  NBSP: "\u00a0",
  FIELDS: ["label", "district", "area_m2", "price_eur"],
  MONTHS: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
    "November", "December"],
  EVIDENCE: {
    descriptive: "Descriptive: 50 or more sales",
    limited: "Limited: 20 to 49 sales",
    sparse: "Sparse: 5 to 19 sales",
  },
  WITHHELD: {
    suppressed: "Price masked by the source",
    no_transactions: "No sales in this group",
    missing: "No row for this group",
  },

  // "1800.00" becomes "1 800,00" with a no-break space.
  number(value) {
    const [units, decimals] = String(value).split(".");
    const grouped = units.replace(/\B(?=(\d{3})+$)/g, UI.NBSP);
    return decimals === undefined ? grouped : grouped + "," + decimals;
  },

  euros(value) {
    return UI.number(value) + UI.NBSP + "\u20ac";
  },

  perSquareMetre(value) {
    return UI.euros(value) + "/m\u00b2";
  },

  area(value) {
    return UI.number(value) + UI.NBSP + "m\u00b2";
  },

  band(band) {
    return UI.number(band.lower) + " to " + UI.area(band.upper);
  },

  // "2025-12" becomes "December 2025".
  month(text) {
    return UI.MONTHS[Number(text.slice(5, 7)) - 1] + " " + text.slice(0, 4);
  },

  months(range) {
    return UI.month(range.from) + " to " + UI.month(range.to);
  },

  // "2026-12-02T09:00:00Z" becomes "2 December 2026, 09:00:00 UTC".
  time(text) {
    return Number(text.slice(8, 10)) + " " + UI.month(text) + ", " + text.slice(11, 19) + " UTC";
  },

  // The published difference in words: a figure, or null when it is zero after rounding, and the rest of the phrase.
  difference(text) {
    if (/^-?0+(\.0+)?$/.test(text)) return { figure: null, words: "equal to the group median after rounding" };
    const below = text.startsWith("-");
    const figure = UI.number(below ? text.slice(1) : text) + UI.NBSP + "%";
    return { figure, words: (below ? "below" : "above") + " the group median" };
  },

  // Two groups in the order of the server.
  groups(rows) {
    return [
      { title: "With a ratio (20 or more sales)", rows: rows.filter((row) => row.ratio !== null) },
      { title: "Without a ratio", rows: rows.filter((row) => row.ratio === null) },
    ].filter((group) => group.rows.length > 0);
  },

  sales(count) {
    if (count === null) return "none, because the source has no row";
    return UI.number(count) + (count === 1 ? " sale" : " sales");
  },

  results(count) {
    return UI.number(count) + (count === 1 ? " result" : " results");
  },

  coverage(counts) {
    const line = (count, one, many) => ({ count: UI.number(count), words: count === 1 ? one : many });
    return [
      line(counts.with_ratio, "group with 20 or more sales: median and ratio", "groups with 20 or more sales: median and ratio"),
      line(counts.median_only, "group with 5 to 19 sales: median only", "groups with 5 to 19 sales: median only"),
      line(counts.masked, "group with a price masked by the source", "groups with a price masked by the source"),
      line(counts.no_sales, "group without sales", "groups without sales"),
      line(counts.missing, "group without a row in the source data", "groups without a row in the source data"),
    ];
  },

  uses(uses) {
    if (uses.length === 0) return "not given";
    return uses.map((item) => {
      const share = item.share === null ? "share not given" : item.share + UI.NBSP + "%";
      return item.use + " (" + share + ")";
    }).join("; ");
  },

  // The only calculation: two bar widths in percent on one scale that starts at zero.
  barWidths(first, second) {
    const values = [Number(first), Number(second)];
    const largest = Math.max(...values);
    return values.map((value) => (largest > 0 ? (value / largest) * 100 : 0));
  },

  // The view for the fragment of the address. An unknown one keeps the current view, or shows the first one on loading.
  view(hash, current = "apartments") {
    if (hash === "#land") return "land";
    return hash === "" || hash === "#apartments" ? "apartments" : current;
  },

  // The header is record 1, so record 2 is the first typed entry.
  place(row, typed) {
    return typed ? "Entry " + (row - 1) : "Row " + row;
  },

  // The rules of the server start with the name of the field.
  fieldOf(text) {
    return UI.FIELDS.find((name) => text.startsWith(name + " ")) || UI.FIELDS[0];
  },

  landFieldOf(code) {
    return { TUNNUS_FORMAT: "tunnus", PRICE_FORMAT: "price", BUILDINGS_FORMAT: "buildings" }[code] || null;
  },

  sentence(text) {
    return text.charAt(0).toUpperCase() + text.slice(1);
  },

  // What to tell the user when an answer is not about the input.
  failure(error) {
    if (error.code === "UNREACHABLE") return "The local app is not running. Start it again.";
    if (error.code.startsWith("FORBIDDEN_")) return "Reload this page.";
    return UI.sentence(error.text);
  },
};
if (typeof module !== "undefined") module.exports = UI;
