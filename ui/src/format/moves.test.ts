/* A change reads in the unit its number moves by, and in the tone its spec calls good. */

import { expect, test } from "vite-plus/test";

import { moveText, moveTone } from "./moves.ts";

test.each([
  [-0.00311, { change_in: "bps", decimals: 2, kind: "percent" }, "-31.1 bp"],
  [0.017, { decimals: 1, kind: "percent" }, "+1.7 pp"],
  [-0.0031, { decimals: 1, kind: "bps" }, "-31.0 bp"],
  [0.26, { decimals: 2, kind: "ratio" }, "+0.26x"],
  [null, { kind: "percent" }, "—"],
] as const)("%s is written with its sign and its unit", (delta, format, text) => {
  expect(moveText(delta, format)).toBe(text);
});

test.each([
  ["up", 1, 2, "success"],
  ["up", 2, 1, "destructive"],
  ["down", 2, 1, "success"],
  ["neutral", 1, 2, "neutral"],
  ["up", 1, 1, "neutral"],
  ["up", null, 1, "neutral"],
  ["target_zero", -3, 1, "success"],
  ["target_zero", 1, -3, "destructive"],
] as const)("where good is %s, from %s to %s is %s", (good, before, after, tone) => {
  expect(moveTone({ after, before, good })).toBe(tone);
});
