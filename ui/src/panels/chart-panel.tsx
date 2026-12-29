/* A chart panel: Parallax's Chart over one of the run's tables, in any of the perspectives its spec declares. */

import { Chart, useView } from "@basis/ui/analytics";
import type { ChartSelection, Dataset, LayoutInput } from "@basis/ui/analytics";
import { useState } from "react";
import type { ComponentProps, ReactElement } from "react";

import type { ChartPanelSpec, Layout } from "#api/client.ts";
import { inSentence } from "#format/labels.ts";
import { columnLabel, firstPerspective, parallaxLayout, perspectivesOf } from "#spec/layouts.ts";

import { filtersFor, narrowedBy, partOf } from "./cross-filter.ts";
import type { PanelFilter } from "./cross-filter.ts";
import { PanelCard } from "./panel-card.tsx";
import { PerspectiveSwitch } from "./perspective-switch.tsx";
import { useRunDataset } from "./run-dataset.ts";
import type { PanelProps } from "./types.ts";
import { ValueMenu } from "./value-menu.tsx";

/** The kinds whose marks stand for a group, which a click chooses, and what each mark is called. */
const groupMarks: ReadonlyMap<string, "bar" | "slice"> = new Map([
  ["bar", "bar"],
  ["pie", "slice"],
  ["waterfall", "bar"],
]);

/** How a value of `column` is chosen from the layout: by a click on a mark that stands for one, or from the menu. */
function chosenBy({ chart, group_by: groups }: Layout, column: string): PanelFilter["by"] {
  if (chart?.kind === "scatter" && chart.id === column) {
    return "dot";
  }
  const mark = groupMarks.get(chart?.kind ?? "");
  return mark !== undefined && groups?.[0] === column ? mark : "menu";
}

/** The most names a card grows for. */
const mostRows = 60;

/** The column whose values are named down the chart's side: a heatmap's rows, or the groups of bars that run across. */
function namedDown({ chart, group_by: groups, split_by: rows }: Layout): string | undefined {
  if (chart?.kind === "heatmap") {
    return rows?.[0];
  }
  return chart?.kind === "bar" && chart.horizontal === true ? groups?.[0] : undefined;
}

/** The card of a chart with names down its side: it is as tall as they need, since a chart short of room leaves out every
 * other one. */
function NamedRowsCard({
  dataset,
  layout,
  rowsBy,
  ...card
}: ComponentProps<typeof PanelCard> & {
  readonly dataset: Dataset;
  readonly layout: LayoutInput;
  readonly rowsBy: string;
}): ReactElement {
  const { frame } = useView(
    dataset,
    {
      filters: layout.filters ?? [],
      group_by: [rowsBy],
      measures: [{ aggregate: "count", column: rowsBy }],
    },
    { viewport: { columnCount: 1, firstColumn: 0, firstRow: 0, rowCount: mostRows } },
  );
  const most = layout.top_n?.n ?? mostRows;
  return <PanelCard {...card} rows={Math.min(most, frame?.rowCount ?? 0)} />;
}

function ChartPanel(props: PanelProps<ChartPanelSpec>): ReactElement {
  const { spec, run, tab, panel, filters, resets, onFilter, onUnfilter } = props;
  const dataset = useRunDataset(run.id, panel.dataset);
  const [perspective, setPerspective] = useState(firstPerspective);
  const perspectives = perspectivesOf(panel);
  const layout = perspectives.find(({ id }) => id === perspective)?.layout ?? panel.layout;
  const column = panel.cross_filter_column ?? undefined;
  const label = columnLabel(spec, panel.dataset, column ?? "");
  const by = column === undefined ? undefined : chosenBy(layout, column);
  const part = partOf(props, panel, { by, column, label: inSentence(label) });
  const drawn = parallaxLayout(layout, filtersFor(spec, panel, filters));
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
      {column === undefined || part.by === undefined ? null : (
        <ValueMenu
          column={column}
          dataset={dataset}
          label={label}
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
      layout={drawn}
      {...(column === undefined ? {} : { onSelect: choose })}
    />
  );
  const rowsBy = namedDown(layout);
  return rowsBy === undefined ? (
    <PanelCard actions={actions} filter={part} panel={panel}>
      {chart}
    </PanelCard>
  ) : (
    <NamedRowsCard
      actions={actions}
      dataset={dataset}
      filter={part}
      layout={drawn}
      panel={panel}
      rowsBy={rowsBy}
    >
      {chart}
    </NamedRowsCard>
  );
}

export { ChartPanel };
