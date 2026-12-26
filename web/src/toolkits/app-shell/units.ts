// Amounts in a person's own units: the same rules as `amount` in Bugalug's bugalug/periods.py, and the same table (amount-table.json) is
// read by both languages' tests, so they cannot drift. bytes: "850 MB", "1.2 GB" (1024-based, as every plan's storage number is; KB MB GB TB;
// one decimal at most, ".0" dropped; below a KB "N bytes"); seconds: "27 min", "1 h 30 min", "45 s" (whole minutes, rounded down);
// credits (one cent each): "$24.00"; counts: "186", "1,200".
export type Unit = "bytes" | "seconds" | "credits" | "count" | "tokens";

export const UNITS: readonly Unit[] = ["bytes", "seconds", "credits", "count", "tokens"];

/** What to name the stored unit beside a field where a person types a limit in it. */
export const UNIT_SUFFIX: Record<Unit, string> = { bytes: "bytes", seconds: "seconds", credits: "credits (one cent each)", count: "", tokens: "tokens" };

const halfUp = (x: number): number => Math.floor(x + 0.5);
const commas = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");

export function unitOf(unit: string | undefined | null): Unit {
  return (UNITS as readonly string[]).includes(unit ?? "") ? (unit as Unit) : "count";
}

export function amount(n: number, unit: string = "count"): string {
  const u = unitOf(unit);
  const v = Math.max(0, Number(n));
  if (u === "credits") {
    const cents = halfUp(v);
    return `$${commas(Math.floor(cents / 100))}.${String(cents % 100).padStart(2, "0")}`;
  }
  if (u === "seconds") {
    const s = halfUp(v);
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60);
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h` + (m % 60 ? ` ${m % 60} min` : "");
  }
  if (u === "bytes") {
    if (v < 1024) {
      const b = halfUp(v);
      return `${b} byte${b === 1 ? "" : "s"}`;
    }
    let i = 1;
    while (i < 4 && halfUp((v / 1024 ** i) * 10) / 10 >= 1024) i++;
    const tenths = halfUp((v / 1024 ** i) * 10);
    const whole = Math.floor(tenths / 10), frac = tenths % 10;
    return `${commas(whole)}${frac ? "." + frac : ""} ${["KB", "MB", "GB", "TB"][i - 1]}`;
  }
  if (u === "tokens") {
    const t = halfUp(v);
    if (t < 1000) return `${t} token${t === 1 ? "" : "s"}`;
    if (t < 999500) return `about ${halfUp(v / 1000)} thousand tokens`;
    const tenths = halfUp(v / 100000);
    return `about ${commas(Math.floor(tenths / 10))}${tenths % 10 ? "." + (tenths % 10) : ""} million tokens`;
  }
  return commas(halfUp(v));
}

export const NO_RESET_LINE = "No reset: it's how much you keep.";
const NO_RESET = "no reset: it is how much you keep";

/** The window a line speaks of: a period with its reset ("this month, resets 1 January"), or none ("no reset: ..."). */
export type LineWindow = { noReset: true; reset: string } | { noReset: false; words: string };

const endWords = (w: LineWindow): string =>
  w.noReset ? (w.reset === NO_RESET ? NO_RESET_LINE : w.reset.charAt(0).toUpperCase() + w.reset.slice(1) + ".") : w.words + ".";

/** "186 of 200 left this month, resets 1 January." / "1.2 GB of 2 GB left. No reset: it's how much you keep." (`leftWords` in bugalug/periods.py). */
export function leftWords(left: number | null, limit: number | null, window: LineWindow, unit: string = "count", used = 0): string {
  if (limit === null || left === null) return `No limit set. ${amount(used, unit)} used${window.noReset ? ". " : " "}${endWords(window)}`;
  const head = `${amount(left, unit)} of ${amount(limit, unit)} left`;
  return window.noReset ? `${head}. ${endWords(window)}` : `${head} ${endWords(window)}`;
}
