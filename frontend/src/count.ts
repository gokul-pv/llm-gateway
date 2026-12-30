/** A whole number as people copy it from a provider's page: "250000", "250,000", "250K" or "1.5M".
 * Undefined: it is something else. */
export function readCount(text: string): number | undefined {
  const found = /^(\d{1,3}(?:,\d{3})+|\d{1,12})(\.\d{1,6})?\s*([km]?)$/i.exec(text.trim());
  if (!found) return undefined;
  const times = { "": 1, k: 1_000, m: 1_000_000 }[(found[3] ?? "").toLowerCase()] ?? 1;
  const value = Math.round(Number((found[1] ?? "").replaceAll(",", "") + (found[2] ?? "")) * 1e6) / 1e6;
  const all = Number((value * times).toFixed(6));
  return Number.isInteger(all) && all >= 1 && all <= 1e12 ? all : undefined;
}
