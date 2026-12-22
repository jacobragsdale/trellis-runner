/* A chart panel: Parallax's Chart over one of the run's tables, in any of the perspectives its spec declares. */

import { Chart, useView } from "@basis/ui/analytics";
import type { ChartSelection, Dataset } from "@basis/ui/analytics";
import { useState } from "react";
import type { ComponentProps, ReactElement } from "react";

import type { ChartPanelSpec, Layout } from "#api/client.ts";
import { columnLabel, firstPerspective, parallaxLayout, perspectivesOf } from "#spec/layouts.ts";

import { filtersFor, narrowedBy } from "./cross-filter.ts";
import { PanelCard } from "./panel-card.tsx";
import { PerspectiveSwitch } from "./perspective-switch.tsx";
import { useRunDataset } from "./run-dataset.ts";
import type { PanelProps } from "./types.ts";
import { ValueMenu } from "./value-menu.tsx";

/** The kinds whose marks stand for a group, which a click chooses. */
const groupKinds: ReadonlySet<string> = new Set(["bar", "pie", "waterfall"]);

/** Whether a click on one of the layout's marks chooses a value of `column`. */
function clickChooses({ chart, group_by: groups }: Layout, column: string): boolean {
  if (chart === null || chart === undefined) {
    return false;
  }
  return chart.kind === "scatter"
    ? chart.id === column
    : groupKinds.has(chart.kind) && groups?.[0] === column;
}

/** The most rows a heatmap's card grows for. */
const mostRows = 60;

/** The card of a heatmap, whose rows each write their name down its side: it is as tall as they need. */
function HeatmapCard({
  dataset,
  rowsBy,
  ...card
}: ComponentProps<typeof PanelCard> & {
  readonly dataset: Dataset;
  readonly rowsBy: string;
}): ReactElement {
  const { frame } = useView(
    dataset,
    { group_by: [rowsBy], measures: [{ aggregate: "count", column: rowsBy }] },
    { viewport: { columnCount: 1, firstColumn: 0, firstRow: 0, rowCount: mostRows } },
  );
  return <PanelCard {...card} rows={frame?.rowCount ?? 0} />;
}

function ChartPanel(props: PanelProps<ChartPanelSpec>): ReactElement {
  const { spec, run, tab, panel, filters, resets, onFilter, onUnfilter } = props;
  const dataset = useRunDataset(run.id, panel.dataset);
  const [perspective, setPerspective] = useState(firstPerspective);
  const perspectives = perspectivesOf(panel);
  const layout = perspectives.find(({ id }) => id === perspective)?.layout ?? panel.layout;
  const column = panel.cross_filter_column ?? undefined;
  const choose = (selection: ChartSelection | null): void => {
    if (selection === null) {
      onUnfilter(panel.id);
    } else if (narrowedBy(spec, tab, { column: selection.column, source: panel.id }) > 0) {
      onFilter({ ...selection, source: panel.id });
    }
  };
  const actions = (
    <div className="flex items-center gap-2">
      <PerspectiveSwitch
        current={perspective}
        onChange={setPerspective}
        perspectives={perspectives}
        title={panel.title}
      />
      {column === undefined || clickChooses(layout, column) ? null : (
        <ValueMenu
          column={column}
          dataset={dataset}
          label={columnLabel(spec, panel.dataset, column)}
          onChoose={(choice) => {
            onFilter({ ...choice, column, source: panel.id });
          }}
        />
      )}
    </div>
  );
  const chart = (
    <Chart
      className="min-h-0 flex-1"
      dataset={dataset}
      key={`${perspective} ${String(resets)}`}
      label={panel.title}
      layout={parallaxLayout(layout, filtersFor(spec, panel, filters))}
      {...(column === undefined ? {} : { onSelect: choose })}
    />
  );
  const rowsBy = layout.chart?.kind === "heatmap" ? layout.split_by?.[0] : undefined;
  return rowsBy === undefined ? (
    <PanelCard actions={actions} panel={panel}>
      {chart}
    </PanelCard>
  ) : (
    <HeatmapCard actions={actions} dataset={dataset} panel={panel} rowsBy={rowsBy}>
      {chart}
    </HeatmapCard>
  );
}

export { ChartPanel };
