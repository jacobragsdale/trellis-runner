/* What each variant of a sweep trades off: the spec's two measures against each other, and which points no other beats. */

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@basis/ui";
import { Chart } from "@basis/ui/analytics";
import type { ReactElement } from "react";

import type { SweepDetail } from "#api/client.ts";
import { inSentence } from "#format/labels.ts";

import { accepted, frontierOf, standing, variant } from "./frontier.ts";

/** Which way is better on each axis, as the spec's `frontier` names it. */
const directions = {
  max_x_max_y: "Up and to the right is better.",
  max_x_min_y: "Down and to the right is better.",
  min_x_max_y: "Up and to the left is better.",
  min_x_min_y: "Down and to the left is better.",
} as const;

interface FrontierChartProps {
  readonly sweep: SweepDetail;
  /** Called with the label of the point clicked, or null when it is let go. */
  readonly onSelect: (label: string | null) => void;
}

function FrontierChart({ sweep, onSelect }: FrontierChartProps): ReactElement {
  const { rows, x, y, formats } = frontierOf(sweep);
  return (
    <Card className="h-120" size="sm">
      <CardHeader variant="band">
        <CardTitle>
          {sweep.y_axis.label} against {inSentence(sweep.x_axis.label)}
        </CardTitle>
        <CardDescription>
          {sweep.reading} {directions[sweep.frontier]} A larger dot accepted more.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col">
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
          settings={{ id: variant, size: accepted, tooltip: [accepted] }}
          x={x}
          y={y}
        />
      </CardContent>
    </Card>
  );
}

export { FrontierChart };
