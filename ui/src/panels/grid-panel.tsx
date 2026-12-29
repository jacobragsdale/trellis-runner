/* A grid panel: Parallax's Grid over one of the run's tables. Where its spec names a cross-filter, a click on a row
 * narrows the tab's other panels to that row's value. */

import { Grid } from "@basis/ui/analytics";
import type { GridCell } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import type { GridPanelSpec } from "#api/client.ts";
import { inSentence } from "#format/labels.ts";
import { columnLabel, firstPerspective, parallaxLayout, perspectivesOf } from "#spec/layouts.ts";

import { filtersFor, partOf } from "./cross-filter.ts";
import { PanelCard } from "./panel-card.tsx";
import { PerspectiveSwitch } from "./perspective-switch.tsx";
import { useRunDataset } from "./run-dataset.ts";
import type { PanelProps } from "./types.ts";
import { ValueMenu } from "./value-menu.tsx";

function GridPanel(props: PanelProps<GridPanelSpec>): ReactElement {
  const { spec, run, panel, filters, onFilter } = props;
  const dataset = useRunDataset(run.id, panel.dataset);
  const [perspective, setPerspective] = useState(firstPerspective);
  const perspectives = perspectivesOf(panel);
  const layout = perspectives.find(({ id }) => id === perspective)?.layout ?? panel.layout;
  const column = panel.cross_filter_column ?? undefined;
  // The grid names a clicked row by its key column, so the column that filters is the key where there is one.
  const rowKey = column ?? panel.row_key ?? undefined;
  const label = columnLabel(spec, panel.dataset, column ?? "");
  const part = partOf(props, panel, { by: "row", column, label: inSentence(label) });
  const choose = (cell: GridCell): void => {
    if (column !== undefined && cell.key !== null && part.by !== undefined) {
      onFilter({ column, label: cell.key, source: panel.id, value: cell.key });
    }
  };
  return (
    <PanelCard
      actions={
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
      }
      filter={part}
      panel={panel}
    >
      <div className="min-h-0 flex-1">
        <Grid
          asOf={run.as_of_date}
          dataset={dataset}
          defaultLayout={parallaxLayout(layout)}
          externalFilters={[...filtersFor(spec, panel, filters)]}
          key={perspective}
          label={panel.title}
          rowKey={rowKey}
          toolbar={{ group: false }}
          {...(column === undefined ? {} : { onCellClick: choose })}
        />
      </div>
    </PanelCard>
  );
}

export { GridPanel };
