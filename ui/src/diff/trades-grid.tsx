/* Every trade of either run, matched by the spec's key, with what changed first. */

import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Num,
  ToggleGroup,
  ToggleGroupItem,
} from "@basis/ui";
import { Grid } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import type { TradeDiffSummary } from "#api/client.ts";
import { valueText } from "#format/value-text.ts";
import { PerspectiveSwitch } from "#panels/perspective-switch.tsx";
import { useDiffDataset } from "#panels/run-dataset.ts";

import type { DiffTableProps } from "./breakdown-chart.tsx";
import { tradeFilters, tradeViews, tradesLayout } from "./changes.ts";
import type { TradeColumns, TradeView } from "./changes.ts";

/** The names a workspace's own wide grids give the two. */
const columnSets = [
  { id: "key", label: "Key columns" },
  { id: "every", label: "Every column" },
] as const satisfies readonly { readonly id: TradeColumns; readonly label: string }[];
const millions = { abbreviate: "millions", decimals: 2, kind: "currency" } as const;

function countsOf(summary: TradeDiffSummary): Readonly<Record<TradeView, number>> {
  const changed = summary.added_count + summary.removed_count + summary.modified_count;
  return {
    added: summary.added_count,
    all: changed + summary.unchanged_count,
    changed,
    modified: summary.modified_count,
    removed: summary.removed_count,
    unchanged: summary.unchanged_count,
  };
}

function TradesGrid({
  spec,
  base,
  compare,
  summary,
}: DiffTableProps & { readonly summary: TradeDiffSummary }): ReactElement {
  const dataset = useDiffDataset({
    base_run_id: base.id,
    compare_run_id: compare.id,
    kind: "trades",
  });
  const [view, setView] = useState<TradeView>("changed");
  const [columns, setColumns] = useState<TradeColumns>("key");
  const counts = countsOf(summary);
  return (
    <Card className="h-160" size="sm">
      <CardHeader variant="band">
        <CardTitle>Trades</CardTitle>
        <CardDescription>
          Gross {valueText(summary.base_gross_usd, millions)} to{" "}
          {valueText(summary.compare_gross_usd, millions)},{" "}
          {valueText(summary.delta_gross_usd, millions, true)}
        </CardDescription>
        <CardAction>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <PerspectiveSwitch
              current={columns}
              onChange={(next) => {
                setColumns(next === "every" ? "every" : "key");
              }}
              perspectives={columnSets}
              title="Trades"
            />
            <span className="inline-flex rounded-md bg-card">
              <ToggleGroup
                aria-label="Trades to show"
                onValueChange={(next) => {
                  if (next !== null) {
                    setView(next);
                  }
                }}
                size="sm"
                spacing={0}
                value={view}
                variant="outline"
              >
                {(["changed", "added", "removed", "modified", "unchanged", "all"] as const).map(
                  (each) => (
                    <ToggleGroupItem key={each} value={each}>
                      <span>
                        {tradeViews[each]} (<Num value={counts[each]} />)
                      </span>
                    </ToggleGroupItem>
                  ),
                )}
              </ToggleGroup>
            </span>
          </div>
        </CardAction>
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col">
        <div className="min-h-0 flex-1">
          <Grid
            asOf={compare.as_of_date}
            dataset={dataset}
            defaultLayout={tradesLayout(spec, columns)}
            externalFilters={tradeFilters(view)}
            key={columns}
            label="Trades of either run"
            toolbar={{ group: false }}
          />
        </div>
      </CardContent>
    </Card>
  );
}

export { TradesGrid };
