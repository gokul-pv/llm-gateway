/** Money is a whole number of nano-dollars (billionths of a dollar), as in the backend. A
 * JavaScript number counts exactly up to 9 million dollars of them. We never calculate with
 * fractions, because 0.1 + 0.2 is not 0.3 for a computer. */

const NANOS = 9; // digits after the point

/** "12.50" becomes 12500000000. Undefined: not an amount, or finer than a nano-dollar. */
export function readDollars(text: string): number | undefined {
  const found = /^\$?\s*(\d{1,7})(?:\.(\d{1,9}))?$/.exec(text.trim());
  if (!found) return undefined;
  const value = Number((found[1] ?? "") + (found[2] ?? "").padEnd(NANOS, "0"));
  return Number.isSafeInteger(value) ? value : undefined;
}

/** Everything, without zeros at the end, but at least cents: "$0.000123", "$12.50". */
export function exactDollars(nanos: number): string {
  const digits = String(nanos).padStart(NANOS + 1, "0");
  const whole = digits.slice(0, -NANOS).replace(/\B(?=(\d{3})+$)/g, ",");
  const rest = digits.slice(-NANOS).replace(/0+$/, "").padEnd(2, "0");
  return `$${whole}.${rest}`;
}

/** For reading at a glance: cents, or the first two digits of less than a cent. The exact
 * amount is in the title of the element. */
export function dollars(nanos: number): string {
  if (nanos === 0) return "$0.00";
  const digits = String(nanos).length;
  const keep = nanos >= 10 ** (NANOS - 2) ? NANOS - 2 : Math.max(digits - 2, 0);
  const step = 10 ** keep;
  return exactDollars(Math.round(nanos / step) * step);
}
