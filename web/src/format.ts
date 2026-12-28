// Display helpers. Amounts arrive as exact decimal strings from the server and
// are formatted for reading only; the digits are never recomputed here.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];

export function money(value: string | null | undefined, currency?: string | null, opts: { sign?: boolean } = {}): string {
  if (value == null) return "—";
  const negative = value.startsWith("-");
  const [whole, fraction = "00"] = value.replace("-", "").split(".");
  const grouped = groupDigits(whole, currency);
  const sign = negative ? "−" : opts.sign && value !== "0.00" ? "+" : "";
  const symbol = currencySymbol(currency);
  return `${sign}${symbol}${grouped}.${fraction.padEnd(2, "0").slice(0, 2)}`;
}

function groupDigits(digits: string, currency?: string | null): string {
  return currency === "INR"
    ? digits.replace(/(\d)(?=(\d\d)*\d{3}$)/g, "$1,") // lakh and crore grouping
    : digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/** "2 November" for a day of a "2025-11" month. */
export function dayOfMonth(month: string, day: number): string {
  return `${day} ${MONTHS_LONG[Number(month.split("-")[1]) - 1]}`;
}

export function monthName(month: string): string {
  return MONTHS_LONG[Number(month.split("-")[1]) - 1];
}

export function compactMoney(value: number, currency?: string | null): string {
  const symbol = currencySymbol(currency);
  if (Math.abs(value) >= 1_000_000) return `${symbol}${(value / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (Math.abs(value) >= 10_000) return `${symbol}${Math.round(value / 1000)}K`;
  return `${symbol}${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export function currencySymbol(currency?: string | null): string {
  switch (currency) {
    case "USD": return "$";
    case "EUR": return "€";
    case "GBP": return "£";
    case "INR": return "₹";
    case "JPY": return "¥";
    case undefined: case null: case "": return "";
    default: return `${currency} `;
  }
}

export function monthLabel(month: string, long = false): string {
  const [year, number] = month.split("-").map(Number);
  return `${(long ? MONTHS_LONG : MONTHS)[number - 1]} ${year}`;
}

export function shortMonth(month: string): string {
  return MONTHS[Number(month.split("-")[1]) - 1];
}

export function longDate(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  return `${day} ${MONTHS[month - 1]} ${year}`;
}

/** A bank narration such as "UPI/DR/1234567890/SHOP": noise once the payee is known. */
export function isBankReference(text: string): boolean {
  return /\d{6,}/.test(text) || text.split("/").length > 2;
}

export function titleCase(text: string): string {
  return text.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

const CODES = "USD|EUR|GBP|JPY|CAD|AUD|CHF|INR|CNY";
const SYMBOLS: Record<string, string> = { $: "USD", "€": "EUR", "£": "GBP", "₹": "INR" };

/** Reword machine-style text for reading: "INR 17000.00" to "₹17,000.00", "2025-11" to "November 2025". */
export function readable(text: string): string {
  return text
    .replace(/^Your request is ambiguous: no time period was recognized\. /, "")
    .replace(new RegExp(`\\b(${CODES})\\s?(-?\\d[\\d,]*\\.\\d{2})\\b`, "g"), (_, code, n) => money(n.replace(/,/g, ""), code))
    .replace(new RegExp(`(?<![\\d.,$€£₹])(-?\\d[\\d,]*\\.\\d{2}) (${CODES})\\b`, "g"), (_, n, code) => money(n.replace(/,/g, ""), code))
    .replace(/([$€£₹])\s?(\d[\d,]*\.\d{2})\b/g, (_, s, n) => money(n.replace(/,/g, ""), SYMBOLS[s]))
    .replace(/(?<![\w-])(20\d\d)-(0[1-9]|1[0-2])(?![\w-])/g, (m) => monthLabel(m, true))
    .replace(/\b(\d+) ([a-z]+)\(s\)/g, (_, n, word) => `${n} ${word}${n === "1" ? "" : "s"}`);
}

/** Split readable text into plain runs and amounts ("₹3,459.67"). */
export function splitFigures(text: string): { text: string; figure: boolean }[] {
  const pattern = new RegExp(`(−?(?:[$€£₹¥]|(?:${CODES}) )\\d[\\d,]*(?:\\.\\d{2})?)`, "g");
  return text.split(pattern).map((part, i) => ({ text: part, figure: i % 2 === 1 })).filter((p) => p.text);
}

export interface Row { name: string; total: string }

export const ITEM = /^(?:[-*•]|\d+[.)])\s+/;

/**
 * Lines of an answer, without the list a bar chart can show instead.
 *
 * `listed` is true only if the whole list could be dropped. A sentence or list
 * item counts as part of it only when little but row names and row amounts is
 * in it, so a direct answer or a remark is never lost.
 */
export function answerLines(text: string, rows: Row[], currency: string | null): { lines: string[]; listed: boolean } {
  const amounts = rows.map((r) => money(r.total, currency));
  const names = rows.map((r) => r.name).sort((a, b) => b.length - a.length);
  const onlyRows = (part: string, atLeast: number) => {
    if (amounts.filter((a) => part.includes(a)).length < atLeast) return false;
    let rest = part;
    for (const known of [...amounts, ...names]) rest = rest.split(known).join("");
    return !/[$€£₹¥]/.test(rest) && rest.replace(/[^A-Za-z]/g, "").length <= 14 * atLeast;
  };
  const lines = text.replace(/\*\*|`/g, "").split(/\n+/).map((l) => l.trim()).filter(Boolean);
  if (rows.length < 3) return { lines, listed: false };
  const bare = lines.filter((l) => onlyRows(l, 1)).length >= 3; // a list without bullets, one row a line
  const isItem = (l: string) => ITEM.test(l) || (bare && onlyRows(l, 1));
  const items = lines.filter(isItem);
  if (items.length > 0) {
    return items.every((l) => onlyRows(l, 1)) ? { lines: lines.filter((l) => !isItem(l)), listed: true } : { lines, listed: false };
  }
  let listed = false;
  const kept = lines.map((line) => line.split(/(?<=[.:])\s+(?=[A-Z\d])/).filter((sentence) => {
    const drop = onlyRows(sentence, 3);
    listed ||= drop;
    return !drop;
  }).join(" ")).filter(Boolean);
  return kept.length ? { lines: kept, listed } : { lines, listed: false };
}

/** Round axis ticks: 0, step, 2*step... covering max, using 1/2/2.5/5 x 10^n steps. */
export function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0];
  const raw = max / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let value = 0; value <= max + step * 0.001; value += step) ticks.push(value);
  if (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

/** Tax figures: whole amounts stay whole (tax is rounded by law), INR uses lakh grouping. */
export function taxMoney(value: string | null | undefined, currency?: string | null, opts: { abs?: boolean } = {}): string {
  if (value == null || value === "") return "—";
  const negative = value.startsWith("-") && !/^-0*(\.0*)?$/.test(value);
  const [whole, fraction] = value.replace("-", "").split(".");
  const cents = fraction && /[1-9]/.test(fraction) ? `.${fraction.padEnd(2, "0").slice(0, 2)}` : "";
  const digits = whole.replace(/^0+(?=\d)/, "");
  const grouped = currency === "INR"
    ? digits.replace(/(\d)(?=(\d\d)*\d{3}$)/g, "$1,")
    : digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const symbol = currency === "INR" ? "₹" : currency === "AUD" ? "A$" : currencySymbol(currency);
  return `${negative && !opts.abs ? "−" : ""}${symbol}${grouped}${cents}`;
}

export function percent(value: string | null | undefined): string {
  if (value == null) return "—";
  const number = Number(value);
  return `${Number.isInteger(number) ? number : number.toFixed(2).replace(/0$/, "")}%`;
}

export function daysLabel(days: number): string {
  if (days === 0) return "today";
  if (days < 0) return `${-days} day${days === -1 ? "" : "s"} ago`;
  return `in ${days} day${days === 1 ? "" : "s"}`;
}
