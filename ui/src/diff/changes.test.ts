/* The trades of a comparison: what says which trade it is once, and each number of the two runs side by side. */

import { expect, test } from "vite-plus/test";

import { ModelDetail } from "#api/client.ts";

import fixture from "../../fixtures/model.json" with { type: "json" };
import { tradesLayout } from "./changes.ts";

const { view_spec: spec } = ModelDetail.parse(fixture.response.body);
const { columns = [], titles, pinned } = tradesLayout(spec);

test("a trade's names take a column each, and not one per run", () => {
  for (const name of [...spec.diff.trade_key, "issuer_name"]) {
    expect(columns.filter((column) => column.endsWith(name))).toEqual([name]);
  }
  expect(pinned).toEqual(["change_type"]);
});

test("the key columns are the trade, its issuer and its faces, and fit a laptop", () => {
  const { columns: key = [], column_widths: widths = {} } = tradesLayout(spec, "key");
  expect(key).toEqual([
    "change_type",
    ...spec.diff.trade_key,
    "issuer_name",
    "base_face_usd",
    "compare_face_usd",
  ]);
  // The longest issuer takes 332 pixels, and a card across a 1440-pixel page shows 1119.
  const across = Object.values(widths).reduce((sum, width) => sum + width, 332);
  expect(across).toBeLessThanOrEqual(1119);
});

test("each number stands beside what it was, the face first", () => {
  const pairs = columns.filter((column) => /^(?:base|compare)_/u.test(column));
  expect(pairs.slice(0, 4)).toEqual([
    "base_face_usd",
    "compare_face_usd",
    "base_limit_price",
    "compare_limit_price",
  ]);
  for (const [place, name] of pairs.entries()) {
    expect(name.startsWith(place % 2 === 0 ? "base_" : "compare_")).toBe(true);
  }
  expect(titles?.["base_face_usd"]).toBe("Face, base");
});
