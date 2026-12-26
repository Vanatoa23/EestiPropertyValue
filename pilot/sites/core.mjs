// The rules of src/eesti_property_value/assist.py for other runtimes. No imports, no input or output.
// Areas are in hundredths of m², medians and deviations in hundredths of EUR/m². BigInt fractions decide every amount,
// rounding and order.

/** The arguments break the contract. It never carries their content. */
export class InputError extends Error {}

const BAND_LABEL =
  "group dispersion band (median ± one published standard deviation; unknown coverage), not individual value";
const ORDER = "asking price against the group";
const DISTRICTS = new Map([
  ["0176", "Haabersti"], ["0298", "Kesklinn"], ["0339", "Kristiine"], ["0387", "Lasnamäe"],
  ["0482", "Mustamäe"], ["0524", "Nõmme"], ["0596", "Pirita"], ["0614", "Põhja-Tallinn"],
]);
const BANDS = [["10-29,99", 2999], ["30-40,99", 4099], ["41-54,99", 5499], ["55-69,99", 6999], ["70-249,99", 24999]];
const CONDITIONS = ["unknown", "needs_work", "standard", "renovated"];
const FACTS = ["condition", "floor", "year"];
const REQUIRED = ["district", "area_m2", "price_eur"];
const FIELDS = [...REQUIRED, "label", ...FACTS];
const MAXIMUM_PRICE = 100_000_000;

// Not printable in Python: controls, formats, surrogates, private use, unassigned, separators other than the space.
const NOT_PRINTABLE = /[\p{C}\p{Zl}\p{Zp}]|(?! )\p{Zs}/u;
// Combining marks of Unicode 16 and 17. Python 3.13 has Unicode 15.1, so there they are unassigned and refused.
const LATER_MARKS = new RegExp(
  "[\\u0897\\u1ACF-\\u1AEB\\u{10D69}-\\u{10D6D}\\u{10EFA}-\\u{10EFC}\\u{113B8}-\\u{113E2}\\u{11B60}-\\u{11B67}" +
  "\\u{11F5A}\\u{1611E}-\\u{1612F}\\u{1E5EE}\\u{1E5EF}\\u{1E6E3}-\\u{1E6F5}]", "u");

function requireThat(ok) {
  if (!ok) throw new InputError("INVALID_INPUT");
}

const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);

function whole(value, low, high) {
  requireThat(Number.isSafeInteger(value) && low <= value && value <= high);
  return value;
}

// Lower case instead of full case folding: it can only refuse more.
const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

function district(value) {
  requireThat(typeof value === "string" && !NOT_PRINTABLE.test(value) && !LATER_MARKS.test(value));
  requireThat(value.length > 0 && [...value].length <= 32);
  const text = value.trim();
  for (const [code, name] of DISTRICTS) if (text === code || plain(text) === plain(name)) return code;
  throw new InputError("INVALID_INPUT");
}

function area(value) {
  if (typeof value === "number") return whole(value, 10, 249) * 100;
  requireThat(typeof value === "string" && /^[0-9]{2,3}([.,][0-9]{1,2})?$/.test(value));
  const [units, rest = ""] = value.split(/[.,]/);
  return whole(Number(units + rest.padEnd(2, "0")), 1000, 24999);
}

function listing(row, data) {
  requireThat(isObject(data) && Object.keys(data).every((key) => FIELDS.includes(key)));
  requireThat(REQUIRED.every((key) => Object.hasOwn(data, key)));
  const given = (key) => Object.hasOwn(data, key);
  if (given("label")) requireThat(typeof data.label === "string" && /^[A-Z][0-9]{1,3}$/.test(data.label));
  if (given("condition")) requireThat(CONDITIONS.includes(data.condition));
  if (given("floor")) whole(data.floor, -5, 100);
  if (given("year")) whole(data.year, 1000, 2026);
  return {
    row,
    label: given("label") ? data.label : null,
    district: district(data.district),
    area: area(data.area_m2),
    price: whole(data.price_eur, 1000, MAXIMUM_PRICE),
    unpriced: FACTS.filter(given),
  };
}

/** Round a fraction with a positive denominator to a whole number, halves away from zero. */
function rounded(top, bottom) {
  const size = ((top < 0n ? -top : top) * 2n + bottom) / (bottom * 2n);
  return top < 0n ? -size : size;
}

/** Format a fraction with this many decimals, without a negative zero. */
function fixed(top, bottom, places) {
  const units = rounded(top * 10n ** BigInt(places), bottom);
  const digits = String(units < 0n ? -units : units).padStart(places + 1, "0");
  return `${units < 0n ? "-" : ""}${digits.slice(0, -places)}.${digits.slice(-places)}`;
}

/** Return a published decimal in hundredths, or null. Any other form is a defect of the data, not of the request. */
function hundredths(text) {
  if (text === null) return null;
  const match = /^(-?)([0-9]+)\.([0-9]{2})$/.exec(text);
  if (match === null) throw new Error("unusable statistic");
  return BigInt(match[1] + match[2] + match[3]);
}

const positive = (value) => value !== null && value > 0n;

function tier(count) {
  if (count >= 50) return "descriptive";
  return count >= 20 ? "limited" : "sparse";
}

function compare(groups, item) {
  const [band] = BANDS.find(([, upper]) => item.area <= upper);
  const group = groups.get(`${item.district} ${band}`);
  const median = hundredths(group.median);
  const sd = hundredths(group.sd);
  const available = group.status === "available" && (group.count ?? 0) >= 5 && positive(median);
  const level = available ? tier(group.count) : "withheld";
  const size = BigInt(item.area);
  // Both in hundredths of hundredths of a euro, so the asking price and the group median compare as whole numbers.
  const asked = BigInt(item.price) * 10000n;
  const usual = available ? median * size : null;
  const ranked = level === "limited" || level === "descriptive";
  let dispersion = null;
  let distance = null;
  let reason = group.status === "available" ? "unpublished" : group.status;
  if (available) reason = "below_20_sales";
  if (ranked) {
    reason = "sd_unavailable_or_nonpositive";
    if (positive(sd)) {
      distance = fixed(asked - usual, sd * size, 2);
      const low = (median - sd) * size;
      reason = "nonpositive_lower_end";
      if (low > 0n && rounded(low, 10000n) > 0n) {
        dispersion = {
          low_eur: Number(rounded(low, 10000n)),
          high_eur: Number(rounded((median + sd) * size, 10000n)),
          label: BAND_LABEL,
        };
        reason = null;
      }
    }
  }
  return {
    ratio: ranked ? [asked, usual] : null,
    row: {
      individual_estimate: null,
      reason: "INSUFFICIENT_EVIDENCE",
      row: item.row,
      label: item.label,
      district: DISTRICTS.get(item.district),
      area_m2: fixed(size, 100n, 2),
      area_band_m2: band,
      price_eur: item.price,
      asking_eur_m2: fixed(BigInt(item.price) * 100n, size, 2),
      median_eur_m2: available ? fixed(median, 100n, 2) : null,
      diff_pct: ranked ? fixed((asked - usual) * 100n, usual, 1) : null,
      distance_sd: distance,
      count: group.count,
      status: group.status,
      tier: level,
      unpriced: item.unpriced,
      area_reference: available ? Number(rounded(usual, 10000n)) : null,
      group_dispersion_band: dispersion,
      band_reason: reason,
    },
  };
}

/** Lowest ratio first. The sort is stable, so ties keep the order of the input. */
function byRatio({ ratio: [a, b] }, { ratio: [c, d] }) {
  const difference = a * d - c * b;
  if (difference === 0n) return 0;
  return difference < 0n ? -1 : 1;
}

function rank(status, groups, data) {
  const filter = (key, otherwise) => (Object.hasOwn(data, key) ? data[key] : otherwise);
  requireThat(Array.isArray(data.listings) && data.listings.length >= 1 && data.listings.length <= 50);
  const maximum = whole(filter("max_price_eur", MAXIMUM_PRICE), 1000, MAXIMUM_PRICE);
  const low = area(filter("min_area_m2", 10));
  const high = area(filter("max_area_m2", "249.99"));
  requireThat(low <= high);
  const districts = filter("districts", [...DISTRICTS.keys()]);
  requireThat(Array.isArray(districts) && districts.length >= 1 && districts.length <= DISTRICTS.size);
  const allowed = new Set(districts.map(district));
  const matches = [];
  const excluded = [];
  const insufficient = [];
  data.listings.forEach((entry, index) => {
    const item = listing(index + 1, entry);
    const reasons = [
      ["max_price_eur", item.price > maximum],
      ["min_area_m2", item.area < low],
      ["max_area_m2", item.area > high],
      ["districts", !allowed.has(item.district)],
    ].filter(([, fails]) => fails).map(([key]) => key);
    if (reasons.length > 0) {
      excluded.push({ row: item.row, label: item.label, reasons });
      return;
    }
    const compared = compare(groups, item);
    if (compared.ratio === null) insufficient.push(compared.row);
    else matches.push(compared);
  });
  matches.sort(byRatio);
  return { ...status, order: ORDER, matches: matches.map(({ row }) => row), excluded, insufficient_evidence: insufficient };
}

/**
 * Return the definitions of the three tools and `call(name, data)`, which returns a new result or throws.
 * Only data that declares itself invented gets this far.
 */
export function createTools(data) {
  if (data.status.synthetic !== true) throw new Error("Synthetic data required");
  const { status, rows, tools } = data;
  const groups = new Map(rows.map((group) => [`${group.district} ${group.band}`, group]));
  const functions = new Map([
    ["pilot_status", () => ({ ...status })],
    ["assess_listing", (values) => ({ ...status, ...compare(groups, listing(1, values)).row })],
    ["rank_listings", (values) => rank(status, groups, values)],
  ]);
  const fields = new Map(tools.map((tool) => [tool.name, Object.keys(tool.inputSchema.properties)]));
  return {
    definitions: tools,
    call(name, values) {
      requireThat(functions.has(name) && isObject(values));
      requireThat(Object.keys(values).every((key) => fields.get(name).includes(key)));
      return functions.get(name)(values);
    },
  };
}
