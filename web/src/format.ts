// Display helpers. Amounts arrive as exact decimal strings from the server and
// are formatted for reading only; the digits are never recomputed here.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];

export function money(value: string | null | undefined, currency?: string | null, opts: { sign?: boolean } = {}): string {
  if (value == null) return "—";
  const negative = value.startsWith("-");
  const [whole, fraction = "00"] = value.replace("-", "").split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const sign = negative ? "−" : opts.sign && value !== "0.00" ? "+" : "";
  const symbol = currencySymbol(currency);
  return `${sign}${symbol}${grouped}.${fraction.padEnd(2, "0").slice(0, 2)}`;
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

export function titleCase(text: string): string {
  return text.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

/** Split agent text into plain runs and monetary figures ("USD 3459.67", "-297.47"). */
export function splitFigures(text: string): { text: string; figure: boolean }[] {
  const parts: { text: string; figure: boolean }[] = [];
  const pattern = /(?:[A-Z]{3} )?-?\d[\d,]*\.\d{2}/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > last) parts.push({ text: text.slice(last, index), figure: false });
    parts.push({ text: match[0], figure: true });
    last = index + match[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last), figure: false });
  return parts;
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
