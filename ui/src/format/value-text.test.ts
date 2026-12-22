/* A number reads as its spec's format says: a percentage and a spread are fractions. */

import { expect, test } from "vite-plus/test";

import { columnFormat, entryText, paramText, valueText } from "./value-text.ts";

test.each([
  [0.0458, { decimals: 2, kind: "percent" }, "4.58%"],
  [0.00228, { decimals: 1, kind: "bps", signed: true }, "+22.8 bp"],
  [0, { decimals: 1, kind: "bps", signed: true }, "0.0 bp"],
  [-6300, { abbreviate: "thousands", decimals: 1, kind: "currency" }, "-$6.3K"],
  [4.17, { decimals: 2, kind: "years" }, "4.17 yrs"],
  [0.994, { decimals: 2, kind: "ratio" }, "0.99x"],
  [8043, { decimals: 2, kind: "integer" }, "8,043"],
  [null, { kind: "number" }, "—"],
] as const)("%s reads as its format says", (value, format, text) => {
  expect(valueText(value, format)).toBe(text);
});

test("a param reads by its option's name, its format or a switch's word", () => {
  const options = [{ description: "", label: "Waves by priority", value: "waves" }];
  expect(paramText({ format: null, options }, "waves")).toBe("Waves by priority");
  expect(paramText({ format: null }, true)).toBe("On");
  expect(paramText({ format: { decimals: 0, kind: "percent" } }, 0.4)).toBe("40%");
});

test("a dataset's column reads as whole numbers when it holds them", () => {
  expect(valueText(2, columnFormat({ dtype: "int", format: null }))).toBe("2");
  expect(
    valueText(0.05, columnFormat({ dtype: "float", format: { decimals: 1, percent: true } })),
  ).toBe("5.0%");
});

test.each([
  [0.03, { decimals: 0, kind: "percent" }, "3%"],
  [0.0045, { decimals: 2, kind: "percent" }, "0.45%"],
  [0.0125, { decimals: 0, kind: "percent" }, "1.25%"],
  [0.0025, { decimals: 0, kind: "bps" }, "25bp"],
  [25_000, { decimals: 0, kind: "currency" }, "25,000"],
] as const)("%s is typed as it reads, with no digit rounded away", (value, format, text) => {
  expect(entryText(value, format)).toBe(text);
});
