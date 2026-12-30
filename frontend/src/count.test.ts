import { expect, test } from "vitest";
import { readCount } from "./count";

test.each([
  ["20", 20],
  [" 250,000 ", 250_000],
  ["250K", 250_000],
  ["1.5m", 1_500_000],
  ["1.1K", 1_100],
])("%s is a count", (text, count) => {
  expect(readCount(text)).toBe(count);
});

test.each(["", "0", "-1", "1.5", "1,5", "20 a day", "Unlimited", "1e3", "9999999M"])(
  "%s is no count",
  (text) => {
    expect(readCount(text)).toBeUndefined();
  },
);
