/** The arithmetic behind the charts, apart from the page so that it can be tested. */

import type { Metrics, Usage } from "./api";

export interface Series {
  name: string;
  colour: string;
  values: number[]; // one for each bar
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

type StatusStep = Metrics["statuses"][number];
const LEFT = 499; // the app left before the end

/** How calls ended, from the bottom of a bar to its top. Good ones are grey, so that others stand out. */
const OUTCOMES: { name: string; colour: string; has: (each: StatusStep) => boolean }[] = [
  { name: "Good", colour: "var(--edge)", has: ({ status }) => status !== null && status < 400 },
  { name: "Running, or the app left", colour: "var(--ink)", has: (each) => each.running || each.status === LEFT },
  { name: "Refused", colour: "var(--series-3)", has: ({ status }) => status !== null && status < 500 },
  { name: "Failed", colour: "var(--bad)", has: () => true },
];

/** Each call is in the first outcome that fits. The name tells which statuses there were. */
export function byOutcome({ steps, statuses }: Metrics): Series[] {
  const place = new Map(steps.map((at, index) => [at, index]));
  const all = OUTCOMES.map(() => ({ values: steps.map(() => 0), seen: new Set<string>() }));
  for (const each of statuses) {
    const found = all[OUTCOMES.findIndex(({ has }) => has(each))];
    const at = place.get(each.at);
    if (!found || at === undefined) continue;
    found.values[at] = (found.values[at] ?? 0) + each.calls;
    if (!each.running) found.seen.add(each.status === null ? "no end" : `${each.status}`);
  }
  return OUTCOMES.flatMap(({ name, colour }, index) => {
    const { values = [], seen = new Set() } = all[index] ?? {};
    const about = seen.size ? ` (${[...seen].sort().join(", ")})` : "";
    return values.some((value) => value > 0) ? [{ name: name + about, colour, values }] : [];
  });
}

export interface ModelSteps {
  name: string;
  calls: Series[];
  tokens: Series[];
}

/** The charts of each model, the one with the most calls first. */
export function ofEachModel({ steps, models }: Metrics): ModelSteps[] {
  const names = [...new Set(models.map((each) => `${each.provider}/${each.model}`))];
  const sum = (values: number[]) => values.reduce((all, value) => all + value, 0);
  return names
    .map((name) => {
      const mine = new Map(
        models.filter((each) => `${each.provider}/${each.model}` === name).map((each) => [each.at, each]),
      );
      const row = (label: string, colour: string, what: "calls" | "input_tokens" | "output_tokens") => ({
        name: label,
        colour,
        values: steps.map((at) => mine.get(at)?.[what] ?? 0),
      });
      return {
        name,
        calls: [row("Calls", "var(--series-1)", "calls")],
        tokens: [row("Out", "var(--ink)", "output_tokens"), row("In", "var(--edge)", "input_tokens")].filter(
          ({ values }) => sum(values) > 0,
        ),
        all: sum([...mine.values()].map((each) => each.calls)),
      };
    })
    .sort((a, b) => b.all - a.all)
    .map(({ name, calls, tokens }) => ({ name, calls, tokens }));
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
