/* The runs a comparison opens on, when its address does not name both. */

import { expect, test } from "vite-plus/test";

import { pairOf } from "./pair.ts";

const runs = [{ id: 13 }, { id: 7 }, { id: 3 }];

test.each([
  ["neither", {}, { base: 7, compare: 13 }],
  ["the one compared", { compare: 7 }, { base: 3, compare: 7 }],
  ["the oldest, compared", { compare: 3 }, { base: 13, compare: 3 }],
  ["the base", { base: 13 }, { base: 13, compare: 7 }],
  ["both", { base: 3, compare: 13 }, { base: 3, compare: 13 }],
])("named %s", (_named, wanted, pair) => {
  expect(pairOf(runs, wanted)).toEqual(pair);
});

test("one run has nothing to be compared with", () => {
  expect(pairOf([{ id: 1 }], {})).toBeUndefined();
  expect(pairOf([], {})).toBeUndefined();
});
