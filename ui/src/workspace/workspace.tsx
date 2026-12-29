/* A model's workspace: its spec, drawn over one of its runs. Nothing here knows which model it is. */

import {
  Page,
  PlusIcon,
  RefreshCwIcon,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  usePageCommands,
  useShortcut,
} from "@basis/ui";
import type { ReactElement, RefObject } from "react";
import { useRef, useState } from "react";

import type { ModelDetail, RunDetail, RunSummary } from "#api/client.ts";
import { ModelBadges } from "#catalog/model-badges.tsx";
import { ModelSwitcher } from "#catalog/model-switcher.tsx";
import type { LaunchMode } from "#launch/draft.ts";
import { LaunchRunSheet } from "#launch/launch-run-sheet.tsx";
import { HeldDatasets } from "#panels/held-datasets.tsx";
import { TabView } from "#panels/tab-view.tsx";
import { isActive } from "#runs/active.ts";

import { KpiStrip, PendingKpis } from "./kpi-strip.tsx";
import { Methodology } from "./methodology.tsx";
import { PortfolioInspector } from "./portfolio-inspector.tsx";
import type { Shown } from "./portfolio-inspector.tsx";
import { RunActions } from "./run-actions.tsx";
import { RunAlerts, RunProgress } from "./run-alerts.tsx";
import { RunFiles } from "./run-files.tsx";
import { RunBar } from "./run-bar.tsx";

interface WorkspaceProps {
  readonly model: ModelDetail;
  readonly run: RunDetail;
  readonly runs: readonly RunSummary[];
  /** The tab the address names. */
  readonly tab: string | undefined;
  readonly launch: LaunchMode | undefined;
  readonly onTab: (tab: string) => void;
  readonly onLaunch: (mode: LaunchMode | undefined) => void;
}

/** The run's page, whose `/` goes to the search of the first table in view, as it goes to the search of any other page. */
function useTableSearch(): RefObject<HTMLDivElement | null> {
  const tabs = useRef<HTMLDivElement>(null);
  useShortcut("/", "Search this tab's first table", () => {
    const box = tabs.current?.querySelector<HTMLInputElement>(
      "[role=tabpanel]:not([hidden]) input[type=search]",
    );
    box?.scrollIntoView({ block: "center" });
    box?.focus();
  });
  return tabs;
}

/** The run's tabs. The tables of a tab once opened stay loaded while the run is shown. */
function RunTabs({
  model,
  run,
  tab,
  onTab,
  onLaunch,
}: Pick<WorkspaceProps, "model" | "onLaunch" | "onTab" | "run" | "tab">): ReactElement | null {
  const spec = model.view_spec;
  const current = spec.views.find(({ id }) => id === tab) ?? spec.views[0];
  const [opened, setOpened] = useState<readonly string[]>([]);
  const tabs = useTableSearch();
  if (current === undefined) {
    return null;
  }
  const held = new Set(
    spec.views
      .filter(({ id }) => id === current.id || opened.includes(id))
      .flatMap((view) => view.panels.map((panel) => panel.dataset)),
  );
  return (
    <div ref={tabs}>
      <HeldDatasets datasets={[...held]} runId={run.id} />
      <Tabs
        onValueChange={(next) => {
          if (next !== null) {
            setOpened((before) => [...new Set([...before, current.id, next])]);
            onTab(next);
          }
        }}
        value={current.id}
      >
        <TabsList variant="line">
          {spec.views.map((view) => (
            <TabsTrigger key={view.id} value={view.id}>
              {view.title}
            </TabsTrigger>
          ))}
        </TabsList>
        {spec.views.map((view) => (
          <TabsContent key={view.id} value={view.id}>
            <TabView
              onTweak={() => {
                onLaunch("replay");
              }}
              run={run}
              spec={spec}
              tab={view}
            />
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}

function Workspace(props: WorkspaceProps): ReactElement {
  const { model, run, runs, launch, onLaunch } = props;
  const spec = model.view_spec;
  const noun = spec.portfolio_noun ?? "portfolio";
  const [inspected, setInspected] = useState<Shown>();
  usePageCommands([
    {
      group: spec.short_title,
      icon: PlusIcon,
      id: "launch-new",
      label: `New ${spec.short_title} run`,
      run: () => {
        onLaunch("new");
      },
    },
    {
      group: spec.short_title,
      icon: RefreshCwIcon,
      id: "launch-replay",
      label: `Replay ${run.code} with other params`,
      run: () => {
        onLaunch("replay");
      },
    },
  ]);
  return (
    <Page
      actions={<RunActions modelId={spec.model_id} onLaunch={onLaunch} run={run} />}
      meta={
        <>
          <ModelBadges direction={spec.direction} mandate={spec.mandate} />
          <Methodology model={model} />
          <ModelSwitcher modelId={spec.model_id} />
        </>
      }
      title={spec.title}
    >
      <RunBar
        modelId={spec.model_id}
        noun={noun}
        onInspect={() => {
          setInspected("all");
        }}
        run={run}
        runs={runs}
      />
      <RunFiles run={run} />
      <RunProgress noun={noun} run={run} />
      <RunAlerts
        noun={noun}
        onInspect={setInspected}
        onTweak={() => {
          onLaunch(run.has_results ? "replay" : "clone");
        }}
        run={run}
      />
      {run.has_results ? (
        <>
          <KpiStrip kpis={run.kpis} />
          <RunTabs {...props} key={run.id} />
          <PortfolioInspector
            onClose={() => {
              setInspected(undefined);
            }}
            opened={inspected}
            run={run}
            spec={spec}
          />
        </>
      ) : null}
      {isActive(run.status) ? <PendingKpis kpis={spec.kpis} /> : null}
      <LaunchRunSheet
        mode={launch}
        model={model}
        onClose={() => {
          onLaunch(undefined);
        }}
        source={run}
      />
    </Page>
  );
}

export { Workspace };
