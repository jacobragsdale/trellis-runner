/* A column has one filter at a time, and choosing the same thing twice lets it go. */

import { expect, test } from "vite-plus/test";

import { toggled } from "./cross-filter.ts";

const state = { column: "state", label: "CA", source: "map", value: "CA" };
const rung = { column: "rung", label: "3", source: "ladder", value: 3 };

test("a second choice on a column takes the first one's place", () => {
  const next = { ...state, label: "NY", value: "NY" };
  expect(toggled([state, rung], next)).toEqual([rung, next]);
});

test("the same choice again takes the filter away", () => {
  expect(toggled([state, rung], state)).toEqual([rung]);
});

test("the same value chosen in another panel moves the filter to it", () => {
  const moved = { ...state, source: "table" };
  expect(toggled([state], moved)).toEqual([moved]);
});
