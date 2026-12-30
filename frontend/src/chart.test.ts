import { expect, test } from "vitest";
import type { Metrics, Usage } from "./api";
import { byModel, byOutcome, months, ofEachModel, ticks } from "./chart";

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

test("each call is in one outcome, and in the charts of its model", () => {
  const steps = ["2026-12-30T05:15:00Z", "2026-12-30T05:16:00Z"];
  const [first = "", last = ""] = steps;
  const ended = [200, 402, 404, 499, 502, null].map((status) => ({ at: last, status, running: false, calls: 1 }));
  const named = { provider: "groq", input_tokens: 0, output_tokens: 0 };
  const metrics: Metrics = {
    step_seconds: 60,
    steps,
    statuses: [...ended, { at: first, status: null, running: true, calls: 2 }],
    models: [
      { ...named, at: first, model: "few", calls: 1 },
      { ...named, at: first, model: "many", calls: 2, input_tokens: 83, output_tokens: 23 },
      { ...named, at: last, model: "many", calls: 3 },
    ],
  };
  const told = byOutcome(metrics).map(({ name, values }) => [name, values]);
  expect(told).toEqual([
    ["Good (200)", [0, 1]],
    ["Running, or the app left (499)", [2, 1]],
    ["Refused (402, 404)", [0, 2]],
    ["Failed (502, no end)", [0, 2]],
  ]);
  const [many, few] = ofEachModel(metrics);
  expect([many?.name, few?.name]).toEqual(["groq/many", "groq/few"]);
  expect(many?.calls[0]?.values).toEqual([2, 3]);
  expect(many?.tokens.map(({ name, values }) => [name, values])).toEqual([
    ["Out", [23, 0]],
    ["In", [83, 0]],
  ]);
  expect(few?.tokens).toEqual([]);
});
