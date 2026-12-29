/* A pivot panel: Parallax's Pivot over one of the run's tables. The user may rearrange it; each perspective keeps its
 * own changes until another is chosen. */

import { Pivot } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import type { PivotPanelSpec } from "#api/client.ts";
import { inSentence } from "#format/labels.ts";
import { columnLabel, firstPerspective, parallaxLayout, perspectivesOf } from "#spec/layouts.ts";

import { filtersFor, partOf } from "./cross-filter.ts";
import { PanelCard } from "./panel-card.tsx";
import { PerspectiveSwitch } from "./perspective-switch.tsx";
import { useRunDataset } from "./run-dataset.ts";
import type { PanelProps } from "./types.ts";
import { ValueMenu } from "./value-menu.tsx";

function PivotPanel(props: PanelProps<PivotPanelSpec>): ReactElement {
  const { spec, run, panel, filters, onFilter } = props;
  const dataset = useRunDataset(run.id, panel.dataset);
  const [perspective, setPerspective] = useState(firstPerspective);
  const perspectives = perspectivesOf(panel);
  const layout = perspectives.find(({ id }) => id === perspective)?.layout ?? panel.layout;
  const column = panel.cross_filter_column ?? undefined;
  const label = columnLabel(spec, panel.dataset, column ?? "");
  const part = partOf(props, panel, { by: "menu", column, label: inSentence(label) });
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
        <Pivot
          asOf={run.as_of_date}
          dataset={dataset}
          defaultLayout={parallaxLayout(layout)}
          defaultSettingsOpen={false}
          externalFilters={[...filtersFor(spec, panel, filters)]}
          key={perspective}
          label={panel.title}
        />
      </div>
    </PanelCard>
  );
}

export { PivotPanel };
