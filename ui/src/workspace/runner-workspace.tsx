import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  ButtonLink,
  ErrorAlert,
  Page,
  apiPrefix,
  Num,
} from "@basis/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { runnerCancel, runnerManifest, runnerLogs, runnerModel } from "#api/client.ts";
import { LaunchRunSheet } from "#launch/launch-run-sheet.tsx";
import { useRunsChanged } from "#runs/queries.ts";
import { RunPicker } from "#runs/run-picker.tsx";
import { RunStatusBadge } from "#runs/run-status.tsx";

import { KpiStrip } from "./kpi-strip.tsx";
import { RunActions } from "./run-actions.tsx";
import { RunTabs } from "./workspace.tsx";
import type { WorkspaceProps } from "./workspace.tsx";

function RunnerWorkspace(
  props: Omit<WorkspaceProps, "model"> & { readonly model: WorkspaceProps["model"] | undefined },
): ReactElement {
  const { run, runs, onLaunch, launch } = props;
  const path = "/runs/" + String(run.id);
  const active = run.finished_at === null;
  const invalidate = useRunsChanged();
  const pinned = useQuery({
    queryKey: ["release", run.id],
    queryFn: async ({ signal }) => (await runnerModel(run.id, { signal })).data,
    staleTime: Infinity,
    retry: false,
  });
  const logs = useQuery({
    queryKey: ["logs", run.id, active],
    queryFn: async ({ signal }) => (await runnerLogs(run.id, { signal })).data,
    refetchInterval: active ? 2000 : false,
  });
  const files = useQuery({
    queryKey: ["files", run.id],
    enabled: run.has_results,
    queryFn: async ({ signal }) => (await runnerManifest(run.id, { signal })).data,
  });
  const cancel = useMutation({
    mutationFn: async () => {
      await runnerCancel(run.id, {
        headers: { "X-Trellis-Request": "cancel" },
      });
    },
    onSuccess: invalidate,
  });
  const model = pinned.data;

  return (
    <Page
      title={model?.view_spec.title ?? run.code}
      actions={
        model === undefined || props.model === undefined ? null : (
          <RunActions modelId={run.model_id} onLaunch={onLaunch} run={run} />
        )
      }
    >
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <RunPicker current={run} modelId={run.model_id} runs={runs} />
        <RunStatusBadge status={run.status} />
        <span>As of {run.as_of_date}</span>
        {run.has_results ? (
          <span>
            {run.accepted_count} of {run.portfolio_count} accepted · {run.rejected_count} rejected ·{" "}
            {run.fault_count} faults
          </span>
        ) : null}
        {run.has_results && model !== undefined && props.model !== undefined ? (
          <ButtonLink
            render={
              <Link
                params={{ modelId: run.model_id }}
                search={{ base: run.id }}
                to="/models/$modelId/sweeps"
              />
            }
            size="sm"
            variant="outline"
          >
            Sweep
          </ButtonLink>
        ) : null}
        {active ? (
          <Button
            variant="outline"
            size="sm"
            pending={cancel.isPending}
            disabled={cancel.isSuccess}
            onClick={() => {
              cancel.mutate();
            }}
          >
            Cancel run
          </Button>
        ) : null}
      </div>
      <ErrorAlert error={cancel.error} />
      {run.message !== "" ? (
        <Alert variant={run.status === "Failed" ? "destructive" : "info"}>
          <AlertTitle>{run.message}</AlertTitle>
          {run.error != null ? (
            <AlertDescription>
              {run.error.fields.map((field) => (
                <p key={field.path.join(".")}>
                  {field.path.join(".")} — {field.message}
                </p>
              ))}
            </AlertDescription>
          ) : null}
        </Alert>
      ) : null}
      <div className="grid gap-3 md:grid-cols-2">
        <details className="rounded-md border border-border p-3 text-sm">
          <summary className="cursor-pointer">Run log</summary>
          <ErrorAlert error={logs.error} />
          <div className="mt-2 max-h-64 overflow-auto font-mono text-xs">
            {logs.data?.items.map((entry) => (
              <p key={entry.time + entry.event}>
                {entry.time.slice(11, 19)} {entry.message ?? entry.event} {entry.dataset}{" "}
                {entry.status} {entry.code} {entry.ms == null ? "" : entry.ms + " ms"}
              </p>
            ))}
            {logs.data?.truncated === true ? "Some events are unavailable." : null}
          </div>
        </details>
        {run.has_results ? (
          <details className="rounded-md border border-border p-3 text-sm">
            <summary className="cursor-pointer">Snapshot and results</summary>
            <ErrorAlert error={files.error} />
            <div className="mt-2 max-h-64 space-y-1 overflow-auto">
              {Object.entries(files.data?.files ?? {}).map(([name, size]) => (
                <a
                  className="block truncate text-primary underline"
                  download
                  href={apiPrefix + path + "/files/" + name}
                  key={name}
                >
                  {name} (<Num value={size} /> bytes)
                </a>
              ))}
            </div>
          </details>
        ) : null}
      </div>
      {pinned.isError ? (
        <Alert variant="info">
          <AlertTitle>
            This workspace version is unavailable. The run files remain accessible.
          </AlertTitle>
        </Alert>
      ) : null}
      {model !== undefined && run.has_results ? (
        <>
          <KpiStrip kpis={run.kpis} />
          <RunTabs {...props} model={model} key={run.id} />
        </>
      ) : null}
      {model !== undefined && props.model !== undefined ? (
        <LaunchRunSheet
          mode={launch}
          model={launch === "replay" ? model : props.model}
          onClose={() => {
            onLaunch(undefined);
          }}
          source={run}
        />
      ) : null}
    </Page>
  );
}

export { RunnerWorkspace };
