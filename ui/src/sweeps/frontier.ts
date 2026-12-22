/* A sweep's points as the rows of a chart. */

import type { LayoutFormat } from "@basis/ui/analytics";

import type { SweepDetail } from "#api/client.ts";
import { layoutFormatOf } from "#spec/units.ts";

type Row = Readonly<Record<string, number | string>>;

interface Frontier {
  readonly rows: readonly Row[];
  /** What the across axis runs from and to: past the first and last point, so that neither sits on the chart's edge. */
  readonly range: { readonly from: number; readonly to: number } | undefined;
  /** The chart's columns are named by what they hold, since the chart heads its axes with their names. */
  readonly x: string;
  readonly y: string;
  readonly formats: Readonly<Record<string, Partial<LayoutFormat>>>;
}

/** The column that says which side of the frontier a point is on, and those of its name and its count. */
const standing = "Standing";
const variant = "Variant";
const accepted = "Accepted";

/** The two sides, as the chart's legend names them. The chart draws its series in the order of their names, so the
 * frontier is drawn last and no point it beats covers it. */
const sides = { off: "Dominated", on: "Frontier" } as const;

/** How much of the points' spread the axis leaves free at each end. */
const margin = 0.08;

function rangeOf(values: readonly number[]): Frontier["range"] {
  const from = Math.min(...values);
  const to = Math.max(...values);
  const free = (to - from) * margin;
  return free > 0 ? { from: from - free, to: to + free } : undefined;
}

/** The points that have both numbers. One whose every portfolio was turned down has neither, and is only in the table. */
function frontierOf(sweep: SweepDetail): Frontier {
  const { x_axis: across, y_axis: up } = sweep;
  // Two axes of one name would be one column.
  const x = across.label;
  const y = up.label === x ? `${up.label} (y)` : up.label;
  return {
    range: rangeOf(sweep.points.flatMap(({ x_value: value }) => value ?? [])),
    formats: { [x]: layoutFormatOf(across.format), [y]: layoutFormatOf(up.format) },
    rows: sweep.points.flatMap((point) =>
      point.x_value === null || point.y_value === null
        ? []
        : [
            {
              [accepted]: point.accepted_count,
              [standing]: point.is_frontier ? sides.on : sides.off,
              [variant]: point.label,
              [x]: point.x_value,
              [y]: point.y_value,
            },
          ],
    ),
    x,
    y,
  };
}

export { accepted, frontierOf, sides, standing, variant };
