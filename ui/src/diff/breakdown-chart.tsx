/* Where the two runs put their money, by the dimension the spec compares models of this kind on. */

import {
  Card,
  CardAction,
  CardContent,
  CardHeader,
  CardTitle,
  ToggleGroup,
  ToggleGroupItem,
} from "@basis/ui";
import { Chart } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import type { RunSummary, ViewSpec } from "#api/client.ts";
import { useDiffDataset } from "#panels/run-dataset.ts";

import { breakdownLayout } from "./changes.ts";

interface DiffTableProps {
  readonly spec: ViewSpec;
  readonly base: RunSummary;
  readonly compare: RunSummary;
}

function BreakdownChart({ spec, base, compare }: DiffTableProps): ReactElement {
  const dataset = useDiffDataset({
    base_run_id: base.id,
    compare_run_id: compare.id,
    kind: "breakdown",
  });
  const [shown, setShown] = useState<"both" | "delta">("both");
  return (
    <Card className="h-100" size="sm">
      <CardHeader variant="band">
        <CardTitle>{spec.diff.breakdown_title}</CardTitle>
        <CardAction>
          <span className="inline-flex rounded-md bg-card">
            <ToggleGroup
              aria-label="Show the breakdown as"
              onValueChange={(next) => {
                if (next !== null) {
                  setShown(next);
                }
              }}
              size="sm"
              spacing={0}
              value={shown}
              variant="outline"
            >
              <ToggleGroupItem value="both">Both runs</ToggleGroupItem>
              <ToggleGroupItem value="delta">The change</ToggleGroupItem>
            </ToggleGroup>
          </span>
        </CardAction>
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col">
        <Chart
          className="min-h-0 flex-1"
          dataset={dataset}
          key={shown}
          label={spec.diff.breakdown_title}
          layout={breakdownLayout(spec, { base, compare }, shown === "delta")}
        />
      </CardContent>
    </Card>
  );
}

export { BreakdownChart };
export type { DiffTableProps };
