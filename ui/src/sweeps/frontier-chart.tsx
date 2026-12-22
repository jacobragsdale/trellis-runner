/* What each variant of a sweep trades off: the spec's two measures against each other, and which points no other beats. */

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@basis/ui";
import { Chart } from "@basis/ui/analytics";
import type { ReactElement } from "react";

import type { SweepDetail } from "#api/client.ts";
import { inSentence } from "#format/labels.ts";

import { accepted, coveredBy, frontierOf, sides, standing, variant } from "./frontier.ts";

/** Which way is better on each axis, as the spec's `frontier` names it. */
const directions = {
  max_x_max_y: "Up and to the right is better.",
  max_x_min_y: "Down and to the right is better.",
  min_x_max_y: "Up and to the left is better.",
  min_x_min_y: "Down and to the left is better.",
} as const;

const frontierInk = "var(--primary)";
/** The points another beats are context, so theirs is the gray of a control's edge, the quietest that still stands out from
 * the card, and not a series color. The chart reads its colors from the element it stands in, and gives the first to the
 * first side that has a point. */
const seriesInks = {
  both: {
    "--chart-1": "var(--input)",
    "--chart-2": frontierInk,
  },
  frontier: { "--chart-1": frontierInk },
} as const;

interface FrontierChartProps {
  readonly sweep: SweepDetail;
  /** Called with the label of the point clicked, or null when it is let go. */
  readonly onSelect: (label: string | null) => void;
}

function FrontierChart({ sweep, onSelect }: FrontierChartProps): ReactElement {
  const { rows, x, y, formats, range } = frontierOf(sweep);
  const beaten = rows.some((row) => row[standing] === sides.off);
  const covered = coveredBy(sweep);
  return (
    <Card className="h-120" size="sm">
      <CardHeader variant="band">
        <CardTitle>
          {sweep.y_axis.label} against {inSentence(sweep.x_axis.label)}
        </CardTitle>
        <CardDescription>
          {sweep.reading} {directions[sweep.frontier]} A larger dot accepted more.
          {covered
            .map(([under, over]) => ` The dot of ${under} is under that of ${over}.`)
            .join("")}
        </CardDescription>
      </CardHeader>
      <CardContent
        className="flex min-h-0 flex-1 flex-col"
        style={beaten ? seriesInks.both : seriesInks.frontier}
      >
        <Chart
          className="min-h-0 flex-1"
          formats={formats}
          kind="scatter"
          label={`${sweep.y_axis.label} against ${sweep.x_axis.label}`}
          name={`sweep-${String(sweep.id)}`}
          onSelect={(selection) => {
            onSelect(selection === null ? null : selection.label);
          }}
          rows={rows}
          series={standing}
          settings={{ id: variant, size: accepted, tooltip: [accepted], ...(range && { range }) }}
          x={x}
          y={y}
        />
      </CardContent>
    </Card>
  );
}

export { FrontierChart };
