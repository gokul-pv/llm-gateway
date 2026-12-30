/** The arithmetic behind the charts, apart from the page so that it can be tested. */

import type { Usage } from "./api";

export interface Series {
  name: string;
  colour: string;
  values: number[]; // one for each day
}

type Sum = "calls" | "cost_nanos";

const COLOURS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
const same = (a: { provider: string | null; model: string | null }, b: typeof a) =>
  a.provider === b.provider && a.model === b.model;

/** One row of numbers for each of the first four models, and one for all others together. A model
 * has the same colour in every chart, because the order of `usage.models` decides. */
export function byModel(usage: Usage, sum: Sum): Series[] {
  const place = new Map(usage.days.map((each, index) => [each.day, index]));
  const named = usage.models.filter((each) => each.model !== null).slice(0, COLOURS.length);
  const names = named.map((each) => `${each.provider}/${each.model}`);
  const all = [...names, "Other"].map((name, index) => ({
    name,
    colour: (index < names.length && COLOURS[index]) || "var(--series-other)",
    values: usage.days.map(() => 0),
  }));
  for (const each of usage.model_days) {
    const found = named.findIndex((model) => same(model, each));
    const values = all.at(found)?.values; // not found is -1, and the last one is "Other"
    const at = place.get(each.day);
    if (values && at !== undefined) values[at] = (values[at] ?? 0) + each[sum];
  }
  return all.filter((each) => each.values.some((value) => value > 0));
}

/** Round numbers for the axis, from zero to at least `most`: 1, 2 or 5 with zeros behind. */
export function ticks(most: number): number[] {
  const rough = Math.max(most, 1) / 4;
  const power = 10 ** Math.floor(Math.log10(Math.max(rough, 1)));
  const step = [1, 2, 5, 10].map((each) => each * power).find((each) => each >= rough) ?? power;
  return Array.from({ length: Math.ceil(Math.max(most, 1) / step) + 1 }, (_, n) => n * step);
}

/** "2026-12", "2026-11" and so on, back to the month of the first call. */
export function months(since: string | null, now = new Date()): string[] {
  const found: string[] = [];
  const at = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth()));
  do {
    found.push(at.toISOString().slice(0, 7));
    at.setUTCMonth(at.getUTCMonth() - 1);
  } while (since && at.toISOString().slice(0, 7) >= since.slice(0, 7));
  return found;
}
