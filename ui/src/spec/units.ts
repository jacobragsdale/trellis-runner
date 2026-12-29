/* The unit a rule or a shared resource is measured in, as a format for the page and one for Parallax. A percentage and
 * a spread are fractions, as everywhere in the API. */

import type { LayoutFormat } from "@basis/ui/analytics";

import type { ValueFormat } from "#api/client.ts";

interface UnitFormat {
  readonly value: ValueFormat;
  readonly layout: Partial<LayoutFormat>;
}

const plain: UnitFormat = {
  layout: { decimals: 2 },
  value: { decimals: 2, kind: "number" },
};

const dollars: UnitFormat = {
  layout: { decimals: 0, thousands: true },
  value: { decimals: 0, kind: "currency" },
};

const units: ReadonlyMap<string, UnitFormat> = new Map([
  ["%", { layout: { decimals: 2, percent: true }, value: { decimals: 2, kind: "percent" } }],
  ["bp", { layout: { bps: true, decimals: 0 }, value: { decimals: 0, kind: "bps" } }],
  ["yrs", { layout: { decimals: 2 }, value: { decimals: 2, kind: "years" } }],
  ["x", { layout: { decimals: 2 }, value: { decimals: 2, kind: "ratio" } }],
  ["count", { layout: { decimals: 0 }, value: { decimals: 0, kind: "integer" } }],
  ["$", dollars],
]);

/** The format of a unit as the API names it: `%`, `yrs`, `USD face`. One it does not know is a plain number. */
function unitFormat(unit: string): UnitFormat {
  return units.get(unit) ?? (unit.startsWith("USD") ? dollars : plain);
}

/** The page's format as Parallax's, for a chart of numbers the page has formats for. */
function layoutFormatOf(format: ValueFormat): Partial<LayoutFormat> {
  const decimals = format.kind === "integer" ? 0 : (format.decimals ?? 2);
  return {
    decimals,
    ...(format.kind === "percent" ? { percent: true } : {}),
    ...(format.kind === "bps" ? { bps: true } : {}),
    ...(format.abbreviate === null || format.abbreviate === undefined
      ? {}
      : { abbreviate: format.abbreviate }),
  };
}

export { layoutFormatOf, unitFormat };
