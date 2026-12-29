import { runnerMode } from "#runner.ts";
/* Every run of every model, newest first. */

import {
  ButtonLink,
  Card,
  CardContent,
  Label,
  Money,
  NativeSelect,
  NativeSelectOption,
  Num,
  Page,
  QueryState,
  RelativeTime,
  SearchInput,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TextLink,
} from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useListModels, useListRuns } from "#api/client.ts";
import type { RunSummary } from "#api/client.ts";
import { runStatuses } from "#format/labels.ts";
import { useDebounced } from "#format/debounced.ts";
import { Pager } from "#format/pager.tsx";
import { missing } from "#format/value-text.ts";
import { isActive, listInterval } from "#runs/active.ts";
import { RunStatusBadge } from "#runs/run-status.tsx";

const pageSize = 50;

/** A count that matters only when there is one, in the colour of what it counts. */
function Trouble({
  count,
  fault,
}: {
  readonly count: number;
  readonly fault: boolean;
}): ReactElement {
  if (count === 0) {
    return <span className="text-muted-foreground">0</span>;
  }
  return (
    <span className={fault ? "font-semibold text-destructive" : "font-semibold text-warning"}>
      <Num value={count} />
    </span>
  );
}

function RunRow({
  run,
  model,
}: {
  readonly run: RunSummary;
  readonly model: string;
}): ReactElement {
  const params = { modelId: run.model_id, runId: run.id };
  return (
    <TableRow>
      <TableCell>
        <TextLink render={<Link params={params} to="/models/$modelId/runs/$runId" />}>
          {run.code}
        </TextLink>
      </TableCell>
      <TableCell>{model}</TableCell>
      <TableCell>
        <span className="block max-w-46 truncate" title={run.label}>
          {run.label}
        </span>
      </TableCell>
      <TableCell>
        <RunStatusBadge status={run.status} />
      </TableCell>
      <TableCell variant="numeric">
        <Num value={run.accepted_count} />
        <span className="text-muted-foreground">
          /<Num value={run.portfolio_count} />
        </span>
      </TableCell>
      <TableCell variant="numeric">
        <Trouble count={run.rejected_count} fault={false} />
      </TableCell>
      <TableCell variant="numeric">
        <Trouble count={run.fault_count} fault />
      </TableCell>
      <TableCell variant="numeric">
        <Num value={run.proposal_count} />
      </TableCell>
      {runnerMode ? null : (
        <TableCell variant="numeric">
          <Num value={run.active_order_count} />
        </TableCell>
      )}
      <TableCell variant="numeric">
        <Money abbreviate="M" decimals={0} value={run.gross_notional_usd} />
      </TableCell>
      <TableCell>
        <RelativeTime value={run.created_at} />
      </TableCell>
      <TableCell>
        {runnerMode ? (
          <ButtonLink
            render={<Link params={params} to="/models/$modelId/runs/$runId" />}
            size="xs"
            variant="ghost"
          >
            Open
          </ButtonLink>
        ) : run.has_results ? (
          <span className="flex">
            <ButtonLink
              render={<Link params={params} to="/models/$modelId/runs/$runId/blotter" />}
              size="xs"
              variant="ghost"
            >
              Blotter
            </ButtonLink>
            <ButtonLink
              render={
                <Link
                  params={{ modelId: run.model_id }}
                  search={{ compare: run.id }}
                  to="/models/$modelId/diff"
                />
              }
              size="xs"
              variant="ghost"
            >
              Compare
            </ButtonLink>
          </span>
        ) : (
          <span className="text-muted-foreground">{missing}</span>
        )}
      </TableCell>
    </TableRow>
  );
}

function RunsPage(): ReactElement {
  const { model, status, page = 1, q = "" } = useSearch({ from: "/runs" });
  const settled = useDebounced(q.trim());
  const navigate = useNavigate({ from: "/runs" });
  const models = useListModels();
  const runs = useListRuns(
    {
      limit: pageSize,
      offset: (page - 1) * pageSize,
      ...(model === undefined ? {} : { model_id: model }),
      ...(status === undefined ? {} : { status }),
      ...(settled === "" ? {} : { search: settled }),
    },
    {
      query: {
        placeholderData: keepPreviousData,
        refetchInterval: ({ state }) =>
          state.data?.data.items.some((run) => isActive(run.status)) === true
            ? listInterval
            : false,
      },
    },
  );
  const entries = models.data?.data ?? [];
  const nameOf = (id: string): string =>
    entries.find(({ model_id: held }) => held === id)?.short_title ?? id;
  return (
    <Page
      description="Everything the studio has solved, or is solving, across its models."
      title="Runs"
    >
      <div className="flex flex-wrap items-center gap-3">
        <SearchInput
          aria-label="Search runs"
          className="w-56"
          onValueChange={(text) => {
            void navigate({ search: { model, q: text === "" ? undefined : text, status } });
          }}
          placeholder="Code or label"
          size="sm"
          value={q}
        />
        <Label htmlFor="runs-model">Model</Label>
        <NativeSelect
          id="runs-model"
          onChange={(event) => {
            const chosen = event.currentTarget.value;
            void navigate({
              search: {
                model: chosen === "" ? undefined : chosen,
                q: q === "" ? undefined : q,
                status,
              },
            });
          }}
          size="sm"
          value={model ?? ""}
        >
          <NativeSelectOption value="">Every model</NativeSelectOption>
          {entries.map((entry) => (
            <NativeSelectOption key={entry.model_id} value={entry.model_id}>
              {entry.short_title}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <Label htmlFor="runs-status">Status</Label>
        <NativeSelect
          id="runs-status"
          onChange={(event) => {
            const chosen = event.currentTarget.value;
            void navigate({
              search: {
                model,
                q: q === "" ? undefined : q,
                status: runStatuses.find((each) => each === chosen),
              },
            });
          }}
          size="sm"
          value={status ?? ""}
        >
          <NativeSelectOption value="">Any status</NativeSelectOption>
          {runStatuses.map((each) => (
            <NativeSelectOption key={each} value={each}>
              {each}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <QueryState
        emptyDescription="Try another search, model or status."
        emptyTitle="No runs match"
        isEmpty={({ items }) => items.length === 0}
        query={runs}
      >
        {({ items, filtered_count: count }) => (
          <Card size="sm">
            <CardContent>
              <div className="flex flex-col gap-3">
                <Table striped>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Run</TableHead>
                      <TableHead>Model</TableHead>
                      <TableHead>Label</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead variant="numeric">Accepted</TableHead>
                      <TableHead variant="numeric">Rejected</TableHead>
                      <TableHead variant="numeric">Faults</TableHead>
                      <TableHead variant="numeric">Proposals</TableHead>
                      {runnerMode ? null : <TableHead variant="numeric">Orders</TableHead>}
                      <TableHead variant="numeric">Gross face</TableHead>
                      <TableHead>Started</TableHead>
                      <TableHead>Open</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {items.map((run) => (
                      <RunRow key={run.id} model={nameOf(run.model_id)} run={run} />
                    ))}
                  </TableBody>
                </Table>
                <Pager
                  count={count}
                  noun="runs"
                  onPage={(next) => {
                    void navigate({
                      search: { model, page: next, q: q === "" ? undefined : q, status },
                    });
                  }}
                  page={page}
                  pageSize={pageSize}
                />
              </div>
            </CardContent>
          </Card>
        )}
      </QueryState>
    </Page>
  );
}

export { RunsPage };
