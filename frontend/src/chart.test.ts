import { expect, test } from "vitest";
import type { Usage } from "./api";
import { byModel, months, ticks } from "./chart";

const nothing = { calls: 0, errors: 0, cost_nanos: 0, input_tokens: 0, output_tokens: 0 };

test("the rows of a chart add up to the sum of each day", () => {
  const days = ["2026-12-01", "2026-12-02"];
  const names = ["a", "b", "c", "d", "e", null];
  const usage = {
    days: days.map((day) => ({ ...nothing, day })),
    models: names.map((model) => ({ ...nothing, provider: "openai", model, median_ms: null })),
    model_days: days.flatMap((day, index) =>
      names.map((model, n) => ({ ...nothing, day, provider: "openai", model, calls: index * 10 + n })),
    ),
  } as unknown as Usage;
  const series = byModel(usage, "calls");
  expect(series.map((each) => each.name)).toEqual([
    "openai/a",
    "openai/b",
    "openai/c",
    "openai/d",
    "Other",
  ]);
  expect(series.at(-1)?.values).toEqual([4 + 5, 14 + 15]);
  const sums = days.map((_, at) => series.reduce((sum, each) => sum + (each.values[at] ?? 0), 0));
  expect(sums).toEqual([15, 75]);
  expect(byModel(usage, "cost_nanos")).toEqual([]);
  const one = byModel({ ...usage, models: usage.models.slice(0, 1) }, "calls");
  expect(one.map((each) => each.colour)).toEqual(["var(--series-1)", "var(--series-other)"]);
});

test.each([
  [0, [0, 1]],
  [1, [0, 1]],
  [6, [0, 2, 4, 6]],
  [882, [0, 500, 1000]],
  [10_000_000, [0, 5_000_000, 10_000_000]],
])("an axis up to %i has round numbers", (most, wanted) => {
  expect(ticks(most)).toEqual(wanted);
});

test("months go back to the first call, also over a new year", () => {
  const now = new Date("2027-01-31T23:59:59Z");
  expect(months("2026-11-30", now)).toEqual(["2027-01", "2026-12", "2026-11"]);
  expect(months(null, now)).toEqual(["2027-01"]);
});
