/* What can be done from a run: start another, solve it again, sweep a param, compare it, trade it or take it away. */

import {
  Button,
  ButtonLink,
  ChevronDownIcon,
  DownloadIcon,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Num,
  PlusIcon,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { RunDetail } from "#api/client.ts";
import { snapshotHref } from "#api/links.ts";
import type { LaunchMode } from "#launch/draft.ts";

interface RunActionsProps {
  readonly modelId: string;
  readonly run: RunDetail | undefined;
  readonly onLaunch: (mode: LaunchMode) => void;
}

function SolvedActions({
  modelId,
  run,
}: {
  readonly modelId: string;
  readonly run: RunDetail;
}): ReactElement {
  return (
    <>
      <ButtonLink
        render={
          <Link params={{ modelId }} search={{ base: run.id }} to="/models/$modelId/sweeps" />
        }
        variant="outline"
      >
        Sweep
      </ButtonLink>
      <ButtonLink
        render={
          <Link params={{ modelId }} search={{ compare: run.id }} to="/models/$modelId/diff" />
        }
        variant="outline"
      >
        Compare
      </ButtonLink>
      <ButtonLink
        render={
          <Link params={{ modelId, runId: run.id }} to="/models/$modelId/runs/$runId/blotter" />
        }
        variant="outline"
      >
        <span>
          Blotter (<Num value={run.proposal_count} />)
        </span>
      </ButtonLink>
      <ButtonLink
        render={
          <a
            aria-label={`Download the snapshot of ${run.code}`}
            download
            href={snapshotHref(run.id)}
          />
        }
        size="icon"
        variant="outline"
      >
        <DownloadIcon />
      </ButtonLink>
    </>
  );
}

function RunActions({ modelId, run, onLaunch }: RunActionsProps): ReactElement {
  return (
    <>
      {run?.has_results === true ? <SolvedActions modelId={modelId} run={run} /> : null}
      {run === undefined ? null : (
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="outline" />}>
            Replay
            <ChevronDownIcon data-icon="inline-end" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-72">
            <DropdownMenuItem
              disabled={!run.has_results}
              onClick={() => {
                onLaunch("replay");
              }}
            >
              <span className="flex flex-col">
                Replay with other params
                <span className="text-xs text-muted-foreground">On the inputs {run.code} had</span>
              </span>
            </DropdownMenuItem>
            <DropdownMenuItem
              onClick={() => {
                onLaunch("clone");
              }}
            >
              <span className="flex flex-col">
                Clone and re-run
                <span className="text-xs text-muted-foreground">
                  Its params, on the model&apos;s current data
                </span>
              </span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      <Button
        onClick={() => {
          onLaunch("new");
        }}
      >
        <PlusIcon data-icon="inline-start" />
        New run
      </Button>
    </>
  );
}

export { RunActions };
