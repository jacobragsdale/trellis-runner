/* A model's workspace, at the run its address names or, without one, at its latest. */

import {
  Button,
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Page,
  QueryState,
} from "@basis/ui";
import { useNavigate, useParams, useSearch } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { RunFiles } from "#workspace/run-files.tsx";
import { useGetModel, useRunnerModel } from "#api/client.ts";
import type { ModelDetail, RunSummary } from "#api/client.ts";
import type { LaunchMode } from "#launch/draft.ts";
import { LaunchRunSheet } from "#launch/launch-run-sheet.tsx";
import { useModelRuns, useRun } from "#runs/queries.ts";
import { Workspace } from "#workspace/workspace.tsx";

/** What of the workspace its address holds: the tab, and the sheet that starts a run. */
function useWorkspaceSearch(): {
  readonly tab: string | undefined;
  readonly launch: LaunchMode | undefined;
  readonly onTab: (tab: string) => void;
  readonly onLaunch: (mode: LaunchMode | undefined) => void;
} {
  const { tab, launch } = useSearch({ strict: false });
  const navigate = useNavigate();
  const set = (changes: { tab?: string; launch?: LaunchMode | undefined }): void => {
    void navigate({
      replace: true,
      resetScroll: false,
      search: (held: Readonly<Record<string, unknown>>) => ({ ...held, ...changes }),
      to: ".",
    });
  };
  return {
    launch,
    onLaunch: (mode) => {
      set({ launch: mode });
    },
    onTab: (next) => {
      set({ tab: next });
    },
    tab,
  };
}

function RunWorkspace({
  runId,
  runs,
}: {
  readonly runId: number;
  readonly runs: readonly RunSummary[];
}): ReactElement {
  const run = useRun(runId);
  const model = useRunnerModel(runId, { query: { staleTime: Infinity, retry: false } });
  const search = useWorkspaceSearch();
  return (
    <QueryState className="min-h-0 flex-1" query={run}>
      {(detail) =>
        model.isError ? (
          <Page
            title={detail.code}
            description="The saved model is unavailable. Run files remain accessible."
          >
            <RunFiles run={detail} />
          </Page>
        ) : (
          <QueryState query={model}>
            {(pinned) => <Workspace {...search} model={pinned} run={detail} runs={runs} />}
          </QueryState>
        )
      }
    </QueryState>
  );
}

/** A model nobody has run. */
function NeverRun({ model }: { readonly model: ModelDetail }): ReactElement {
  const { launch, onLaunch } = useWorkspaceSearch();
  return (
    <Page description={model.view_spec.summary} title={model.view_spec.title}>
      <Empty>
        <EmptyHeader>
          <EmptyTitle>No runs yet</EmptyTitle>
          <EmptyDescription>Its numbers, charts and proposals come from a run.</EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Button
            onClick={() => {
              onLaunch("new");
            }}
          >
            Start the first run
          </Button>
        </EmptyContent>
      </Empty>
      <LaunchRunSheet
        mode={launch}
        model={model}
        onClose={() => {
          onLaunch(undefined);
        }}
        source={undefined}
      />
    </Page>
  );
}

function ModelPage(): ReactElement {
  const { modelId } = useParams({ from: "/data/models/$modelId/" });
  const model = useGetModel(modelId);
  const runs = useModelRuns(modelId);
  return (
    <QueryState className="min-h-0 flex-1" query={model}>
      {(detail) => (
        <QueryState className="min-h-0 flex-1" isEmpty={() => false} query={runs}>
          {({ items }) => {
            const latest = items.find(({ has_results: solved }) => solved) ?? items[0];
            return latest === undefined ? (
              <NeverRun model={detail} />
            ) : (
              <RunWorkspace key={latest.id} runId={latest.id} runs={items} />
            );
          }}
        </QueryState>
      )}
    </QueryState>
  );
}

function RunPage(): ReactElement {
  const { modelId, runId } = useParams({ from: "/data/models/$modelId/runs/$runId/" });
  const runs = useModelRuns(modelId);
  return <RunWorkspace key={runId} runId={runId} runs={runs.data?.data.items ?? []} />;
}

export { ModelPage, RunPage };
