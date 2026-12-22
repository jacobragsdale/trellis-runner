/* One tab of a model's workspace, as its spec lays it out on twelve columns, with the filters its panels share. */

import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@basis/ui";
import { useState } from "react";
import type { ReactElement } from "react";

import type { PanelSpec, RunDetail, ViewSpec, ViewTabSpec } from "#api/client.ts";

import { ChartPanel } from "./chart-panel.tsx";
import { CompliancePanel } from "./compliance-panel.tsx";
import { toggled } from "./cross-filter.ts";
import type { CrossFilter } from "./cross-filter.ts";
import { FilterBar } from "./filter-bar.tsx";
import { GridPanel } from "./grid-panel.tsx";
import { PanelCard } from "./panel-card.tsx";
import { PivotPanel } from "./pivot-panel.tsx";
import { PlanPanel } from "./plan-panel.tsx";
import type { PanelContext } from "./types.ts";

/** What a panel over a table with no rows says in its place. */
function EmptyPanel({ panel }: { readonly panel: PanelSpec }): ReactElement {
  return (
    <PanelCard panel={panel}>
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Nothing here</EmptyTitle>
          <EmptyDescription>
            {panel.empty_message ?? "Nothing to show for this run."}
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    </PanelCard>
  );
}

function Panel({ panel, ...context }: PanelContext & { readonly panel: PanelSpec }): ReactElement {
  const table = context.run.available_datasets.find(({ name }) => name === panel.dataset);
  if (table?.row_count === 0) {
    return <EmptyPanel panel={panel} />;
  }
  switch (panel.type) {
    case "chart": {
      return <ChartPanel {...context} panel={panel} />;
    }
    case "pivot": {
      return <PivotPanel {...context} panel={panel} />;
    }
    case "grid": {
      return <GridPanel {...context} panel={panel} />;
    }
    case "compliance": {
      return <CompliancePanel {...context} panel={panel} />;
    }
    case "plan": {
      return <PlanPanel {...context} panel={panel} />;
    }
    default: {
      // The document lets `type` be left out, since each kind has only one; the API always sends it.
      throw new Error(`The spec has a panel of no known type: ${panel.id}.`);
    }
  }
}

interface TabViewProps {
  readonly spec: ViewSpec;
  readonly run: RunDetail;
  readonly tab: ViewTabSpec;
}

function TabView({ spec, run, tab }: TabViewProps): ReactElement {
  const [filters, setFilters] = useState<readonly CrossFilter[]>([]);
  const [resets, setResets] = useState(0);
  const context: PanelContext = {
    filters,
    onFilter: (chosen) => {
      setFilters((held) => toggled(held, chosen));
    },
    onUnfilter: (source) => {
      setFilters((held) => held.filter((filter) => filter.source !== source));
    },
    resets,
    run,
    spec,
    tab,
  };
  return (
    <div className="flex flex-col gap-3">
      {tab.description === undefined || tab.description === "" ? null : (
        <p className="max-w-5xl text-sm text-muted-foreground">{tab.description}</p>
      )}
      <FilterBar
        filters={filters}
        onClear={() => {
          setFilters([]);
          setResets((count) => count + 1);
        }}
        onRemove={(removed) => {
          setFilters((held) => held.filter((filter) => filter !== removed));
          setResets((count) => count + 1);
        }}
        spec={spec}
        tab={tab}
      />
      <div className="grid gap-4 xl:grid-cols-12">
        {tab.panels.map((panel) => (
          <Panel {...context} key={panel.id} panel={panel} />
        ))}
      </div>
    </div>
  );
}

export { TabView };
