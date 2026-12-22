/* A sweep's points as the rows of a chart. */

import type { LayoutFormat } from "@basis/ui/analytics";

import type { SweepDetail } from "#api/client.ts";
import { layoutFormatOf } from "#spec/units.ts";

type Row = Readonly<Record<string, number | string>>;

interface Frontier {
  readonly rows: readonly Row[];
  /** The chart's columns are named by what they hold, since the chart heads its axes with their names. */
  readonly x: string;
  readonly y: string;
  readonly formats: Readonly<Record<string, Partial<LayoutFormat>>>;
}

/** The column that says which side of the frontier a point is on, and those of its name and its count. */
const standing = "Standing";
const variant = "Variant";
const accepted = "Accepted";

/** The points that have both numbers. One whose every portfolio was turned down has neither, and is only in the table. */
function frontierOf(sweep: SweepDetail): Frontier {
  const { x_axis: across, y_axis: up } = sweep;
  // Two axes of one name would be one column.
  const x = across.label;
  const y = up.label === x ? `${up.label} (y)` : up.label;
  return {
    formats: { [x]: layoutFormatOf(across.format), [y]: layoutFormatOf(up.format) },
    rows: sweep.points.flatMap((point) =>
      point.x_value === null || point.y_value === null
        ? []
        : [
            {
              [accepted]: point.accepted_count,
              [standing]: point.is_frontier ? "On the frontier" : "Beaten by another",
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

export { accepted, frontierOf, standing, variant };
