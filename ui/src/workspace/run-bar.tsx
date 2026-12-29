/* Which run the workspace shows, how it ended and where it came from. */

import { Button, DateTime, Num, TextLink } from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { RunDetail, RunSummary } from "#api/client.ts";
import { plural, runCode } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";
import { RunPicker } from "#runs/run-picker.tsx";
import { RunStatusBadge } from "#runs/run-status.tsx";

import { RunLinks } from "./run-actions.tsx";

interface RunBarProps {
  readonly modelId: string;
  readonly run: RunDetail;
  readonly runs: readonly RunSummary[];
  readonly noun: string;
  readonly onInspect: () => void;
}

/** Where the run came from, when it came from another. */
function Origin({
  modelId,
  run,
}: {
  readonly modelId: string;
  readonly run: RunDetail;
}): ReactElement | null {
  if (run.sweep_id !== null) {
    return (
      <span>
        Promoted from{" "}
        <TextLink
          render={
            <Link
              params={{ modelId, sweepId: run.sweep_id }}
              to="/models/$modelId/sweeps/$sweepId"
            />
          }
        >
          sweep {run.sweep_id}
        </TextLink>
      </span>
    );
  }
  return run.parent_run_id === null ? null : (
    <span>
      Replay of{" "}
      <TextLink
        render={
          <Link params={{ modelId, runId: run.parent_run_id }} to="/models/$modelId/runs/$runId" />
        }
      >
        {runCode(run.parent_run_id)}
      </TextLink>
    </span>
  );
}

function RunBar({ modelId, run, runs, noun, onInspect }: RunBarProps): ReactElement {
  return (
    <section
      aria-label="The run shown"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted-foreground"
    >
      <RunPicker current={run} modelId={modelId} runs={runs} />
      <RunStatusBadge status={run.status} />
      {run.has_results ? (
        <Button onClick={onInspect} size="sm" variant="ghost">
          <span>
            <Num value={run.accepted_count} /> of <Num value={run.portfolio_count} />{" "}
            {plural(noun, run.portfolio_count)} accepted
          </span>
        </Button>
      ) : null}
      <span>As of {run.as_of_date}</span>
      <span>
        Run <DateTime value={run.created_at} />
        {run.seconds === null
          ? null
          : `, in ${valueText(run.seconds, { decimals: 1, kind: "number" })} s`}
      </span>
      <Origin modelId={modelId} run={run} />
      {run.has_results ? <RunLinks modelId={modelId} run={run} /> : null}
    </section>
  );
}

export { RunBar };
