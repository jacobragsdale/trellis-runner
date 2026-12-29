/* A sweep's chart: which side each point is on, and room for the dots at its ends. */

import { expect, test } from "vite-plus/test";

import { SweepDetail } from "#api/client.ts";

import fixture from "../../fixtures/sweep.json" with { type: "json" };
import { coveredBy, frontierOf, sides, standing } from "./frontier.ts";

const sweep = SweepDetail.parse(fixture.response.body);

test("the axis runs past its first and its last point", () => {
  const { range, rows, x } = frontierOf(sweep);
  const values = rows.map((row) => Number(row[x]));
  expect(range?.from).toBeLessThan(Math.min(...values));
  expect(range?.to).toBeGreaterThan(Math.max(...values));
});

test("the frontier is the side that is drawn last", () => {
  expect([sides.on, sides.off].toSorted((a, b) => a.localeCompare(b)).at(-1)).toBe(sides.on);
  const [first, ...rest] = sweep.points;
  expect(first).toBeDefined();
  const beaten = { ...sweep, points: first ? [{ ...first, is_frontier: false }, ...rest] : [] };
  expect(frontierOf(beaten).rows[0]?.[standing]).toBe(sides.off);
});

test("a dominated point under a frontier's dot is named, and one that stands clear is not", () => {
  const [some] = sweep.points;
  if (some === undefined) {
    throw new Error("the fixture's sweep has points");
  }
  const at = (label: string, x: number, y: number, onFrontier: boolean): typeof some => ({
    ...some,
    is_frontier: onFrontier,
    label,
    x_value: x,
    y_value: y,
  });
  const points = [
    at("A", 0, 0, true),
    at("B", 10, 10, true),
    at("under", 9.95, 9.9, false),
    at("clear", 5, 3, false),
    { ...at("nobody", 0, 0, false), x_value: null },
  ];
  expect(coveredBy({ points })).toEqual([["under", "B"]]);
});

test("a variant that nobody was accepted by has no dot", () => {
  const nobody = sweep.points.map((point) => ({ ...point, x_value: null, y_value: null }));
  expect(frontierOf({ ...sweep, points: nobody })).toMatchObject({ range: undefined, rows: [] });
});
