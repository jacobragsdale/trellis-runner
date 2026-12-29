/* One tab of a model's workspace, as its spec lays it out on twelve columns, with the filters its panels share. */

import {
  Button,
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  RefreshCwIcon,
  useShortcut,
} from "@basis/ui";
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

/** What a panel over a table with no rows says in its place: why it has none, and the way on. */
function EmptyPanel({
  panel,
  run,
  spec,
  onTweak,
}: Pick<PanelContext, "onTweak" | "run" | "spec"> & { readonly panel: PanelSpec }): ReactElement {
  const why =
    run.accepted_count === 0
      ? `No ${spec.portfolio_noun ?? "portfolio"} was accepted, so there is nothing to draw.`
      : "Nothing to show for this run.";
  return (
    <PanelCard panel={panel}>
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Nothing here</EmptyTitle>
          <EmptyDescription>{panel.empty_message ?? why}</EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Button onClick={onTweak} size="sm" variant="outline">
            <RefreshCwIcon data-icon="inline-start" />
            Tweak params &amp; replay
          </Button>
        </EmptyContent>
      </Empty>
    </PanelCard>
  );
}

function Panel({ panel, ...context }: PanelContext & { readonly panel: PanelSpec }): ReactElement {
  const table = context.run.available_datasets.find(({ name }) => name === panel.dataset);
  if (table?.row_count === 0) {
    return <EmptyPanel {...context} panel={panel} />;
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
    case undefined:
    default: {
      // The document lets `type` be left out, since each kind has only one; the API always sends it.
      throw new Error(`The spec has a panel of no known type: ${panel.id}.`);
    }
  }
}

/** Escape, while the tab is narrowed. A menu or a drawer over the page takes the key first, and closes. */
function ClearKey({ onClear }: { readonly onClear: () => void }): null {
  useShortcut("escape", "Clear the tab's filters", onClear);
  return null;
}

interface TabViewProps {
  readonly spec: ViewSpec;
  readonly run: RunDetail;
  readonly tab: ViewTabSpec;
  readonly onTweak: () => void;
}

function TabView({ spec, run, tab, onTweak }: TabViewProps): ReactElement {
  const [filters, setFilters] = useState<readonly CrossFilter[]>([]);
  const [resets, setResets] = useState(0);
  const clear = (): void => {
    setFilters([]);
    setResets((count) => count + 1);
  };
  const context: PanelContext = {
    filters,
    onFilter: (chosen) => {
      setFilters((held) => toggled(held, chosen));
    },
    onUnfilter: (source) => {
      setFilters((held) => held.filter((filter) => filter.source !== source));
    },
    onTweak,
    resets,
    run,
    spec,
    tab,
  };
  return (
    <div className="flex flex-col gap-3">
      {filters.length === 0 ? null : <ClearKey onClear={clear} />}
      <FilterBar
        filters={filters}
        hasRows={(run.accepted_count ?? 0) > 0}
        onClear={clear}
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
