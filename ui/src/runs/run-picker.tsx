/* The run a page shows, and the way to any other of the model's. */

import {
  Button,
  ChevronsUpDownIcon,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  NativeSelect,
  NativeSelectOption,
  Num,
  RelativeTime,
  StatusDot,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { RunSummary } from "#api/client.ts";
import { runTones } from "#format/labels.ts";

interface RunPickerProps {
  readonly modelId: string;
  readonly runs: readonly RunSummary[];
  readonly current: RunSummary;
}

/** A menu of the model's runs, each a link to its workspace. */
function RunPicker({ modelId, runs, current }: RunPickerProps): ReactElement {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" />}>
        <StatusDot aria-label={current.status} variant={runTones[current.status]} />
        <span className="tabular-nums">{current.code}</span>
        <span className="max-w-60 truncate">{current.label}</span>
        <ChevronsUpDownIcon data-icon="inline-end" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-110">
        {runs.map((run) => (
          <DropdownMenuItem
            key={run.id}
            render={<Link params={{ modelId, runId: run.id }} to="/models/$modelId/runs/$runId" />}
          >
            <StatusDot aria-label={run.status} variant={runTones[run.status]} />
            <span className="tabular-nums">{run.code}</span>
            <span className="min-w-0 flex-1 truncate">{run.label}</span>
            <span className="text-xs text-muted-foreground">
              <Num value={run.accepted_count} />/<Num value={run.portfolio_count} />
            </span>
            <span className="w-24 text-right text-xs text-muted-foreground">
              <RelativeTime value={run.created_at} />
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

interface RunSelectProps {
  readonly id: string;
  readonly runs: readonly RunSummary[];
  readonly value: number | undefined;
  readonly onChange: (runId: number) => void;
}

/** A field that takes one of the runs given, for a form. */
function RunSelect({ id, runs, value, onChange }: RunSelectProps): ReactElement {
  return (
    <NativeSelect
      className="w-full"
      id={id}
      onChange={(event) => {
        onChange(Number(event.currentTarget.value));
      }}
      value={value === undefined ? "" : String(value)}
    >
      {value === undefined ? (
        <NativeSelectOption disabled value="">
          Choose a run
        </NativeSelectOption>
      ) : null}
      {runs.map((run) => (
        <NativeSelectOption key={run.id} value={String(run.id)}>
          {run.code} · {run.label}
        </NativeSelectOption>
      ))}
    </NativeSelect>
  );
}

export { RunPicker, RunSelect };
