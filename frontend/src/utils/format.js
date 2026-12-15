// Number and value formatting for the result table and charts.
//
// Indian number format groups digits as 12,34,567.89 (lakhs and crores),
// not 1,234,567.89. The browser's built-in Intl.NumberFormat with the
// "en-IN" locale does this for us - no library needed.

const indianNumber = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

// Column-name hints. The backend returns plain values, so we guess the
// meaning of a number from its column name (e.g. "TotalRevenueINR").
const MONEY_PATTERN = /inr|usd|eur|gbp|revenue|amount|fee|price|gmv|discount|spend|paid|sales/i;
const PERCENT_PATTERN = /pct|percent/i;
// A currency code in the name wins (NetAmountUSD -> $). Other money columns get ₹,
// the demo database's currency.
const CURRENCY_SYMBOLS = [[/inr/i, "₹"], [/usd/i, "$"], [/eur/i, "€"], [/gbp/i, "£"]];
// Numbers that must NOT get thousands separators: IDs, and time keys like
// Year = 2026 (not "2,026") or HourOfDay = 13.
const ID_PATTERN = /id$|pincode/i;
const TIME_KEY_PATTERN = /year|hour|month|day|week/i;

function isPlainNumber(value, columnName) {
  if (ID_PATTERN.test(columnName)) return true;
  // "OrderYear" 2026 is plain, but "OrdersPerDay" 187.3 or "RevenueThisMonth" 568027 are measures.
  return TIME_KEY_PATTERN.test(columnName) && Number.isInteger(value) && value >= 0 && value <= 2100
    && !MONEY_PATTERN.test(columnName) && !/orders|count|total|avg|per/i.test(columnName);
}

export function isMoneyColumn(name) {
  return MONEY_PATTERN.test(name) && !PERCENT_PATTERN.test(name);
}

function currencySymbol(columnName) {
  const match = CURRENCY_SYMBOLS.find(([pattern]) => pattern.test(columnName));
  return match ? match[1] : "₹";
}

export function isNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

/** Format one cell for display, using the column name as a hint. */
export function formatValue(value, columnName = "") {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";

  if (isNumber(value)) {
    if (isPlainNumber(value, columnName)) return String(value);
    if (isMoneyColumn(columnName)) return `${currencySymbol(columnName)}${indianNumber.format(value)}`;
    if (PERCENT_PATTERN.test(columnName)) return `${indianNumber.format(value)}%`;
    return indianNumber.format(value);
  }

  // Dates arrive as ISO strings: "2026-03-15T19:42:10" -> "2026-03-15 19:42"
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) {
    return value.slice(0, 16).replace("T", " ");
  }
  return String(value);
}

// Words inside a column name: "MoM"/"YoY", runs of capitals (INR, COD), normal words, numbers.
const WORD_PATTERN = /MoM|YoY|[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+/g;

/** "TotalRevenueINR" -> "Total Revenue INR", "MoMGrowthPct" -> "MoM Growth Pct" (nicer headers). */
export function prettyColumnName(name) {
  return (name.match(WORD_PATTERN) || [name]).join(" ");
}

/**
 * Short numbers for chart axes, Indian style:
 * 1,23,45,678 -> "1.2Cr", 7,40,939 -> "7.4L", 18,106 -> "18.1K", 950 -> "950".
 */
export function formatCompact(value) {
  if (!isNumber(value)) return String(value ?? "");
  const abs = Math.abs(value);
  const trim = (n) => n.toFixed(1).replace(/\.0$/, "");
  if (abs >= 1e7) return `${trim(value / 1e7)}Cr`;
  if (abs >= 1e5) return `${trim(value / 1e5)}L`;
  if (abs >= 1e3) return `${trim(value / 1e3)}K`;
  return indianNumber.format(value);
}

/** 4180 -> "4.2 s", 850 -> "850 ms" */
export function formatDuration(ms) {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}
