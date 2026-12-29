import {
  Alert,
  AlertDescription,
  AlertTitle,
  TextLink,
  Button,
  ErrorAlert,
  apiPrefix,
  Num,
} from "@basis/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { runnerCancel, runnerManifest, runnerLogs } from "#api/client.ts";
import type { RunDetail } from "#api/client.ts";
import { useRunsChanged } from "#runs/queries.ts";

export function RunFiles({ run }: { readonly run: RunDetail }): ReactElement {
  const path = "/runs/" + String(run.id);
  const active = run.finished_at === null;
  const invalidate = useRunsChanged();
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
  return (
    <>
      {" "}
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
      <ErrorAlert error={cancel.error} />
      {run.error !== null && run.error !== undefined && run.error.fields.length > 0 ? (
        <Alert variant={run.status === "Failed" ? "destructive" : "info"}>
          <AlertTitle>Parameter errors</AlertTitle>
          <AlertDescription>
            {run.error.fields.map((field) => (
              <p key={field.path.join(".")}>
                {field.path.join(".")} — {field.message}
              </p>
            ))}
          </AlertDescription>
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
                {entry.status} {entry.code}{" "}
                {entry.ms === null || entry.ms === undefined ? "" : entry.ms + " ms"}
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
                <TextLink
                  className="block"
                  download
                  href={apiPrefix + path + "/files/" + name}
                  key={name}
                >
                  {name} (<Num value={size} /> bytes)
                </TextLink>
              ))}
            </div>
          </details>
        ) : null}
      </div>
    </>
  );
}
