import { expect, test } from "vitest";
import { dollars, exactDollars, readDollars } from "./money";

test.each([
  ["12.50", 12_500_000_000],
  [" $5 ", 5_000_000_000],
  ["0.000000001", 1],
  ["1000000", 10 ** 15],
  ["0.1", 100_000_000],
  ["0", 0],
])("%s dollars are %d nano-dollars", (text, nanos) => {
  expect(readDollars(text)).toBe(nanos);
});

test.each(["", "abc", "1,5", "-1", "1e3", ".5", "5.", "0.0000000001", "99999999", "9999999"])(
  "%s is not an amount",
  (text) => {
    expect(readDollars(text)).toBeUndefined();
  },
);

test.each([
  [0, "$0.00", "$0.00"],
  [1, "$0.000000001", "$0.000000001"],
  [123_456, "$0.00012", "$0.000123456"],
  [9_990_000, "$0.01", "$0.00999"],
  [12_345_678_901, "$12.35", "$12.345678901"],
  [1_234_567_000_000_000, "$1,234,567.00", "$1,234,567.00"],
])("%d nano-dollars are shown as %s", (nanos, short, exact) => {
  expect(dollars(nanos)).toBe(short);
  expect(exactDollars(nanos)).toBe(exact);
});
