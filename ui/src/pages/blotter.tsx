/* A run's proposals, to look over, change within the model's guardrails, and order. */

import {
  ButtonLink,
  Checkbox,
  DownloadIcon,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Num,
  Page,
  QueryState,
  SearchInput,
  Table,
  TableBody,
  TableHead,
  TableHeader,
  TableRow,
  ToggleGroup,
  ToggleGroupItem,
  toast,
} from "@basis/ui";
import type { SortDirection } from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import {
  getCreateOrdersMutationKey,
  useCreateOrders,
  useGetModel,
  useListProposals,
} from "#api/client.ts";
import type { DownloadProposalsParams, Proposal, RunDetail, Side, ViewSpec } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { proposalsCsvHref } from "#api/links.ts";
import { BatchBar } from "#blotter/batch-bar.tsx";
import { BatchRefused } from "#blotter/batch-refused.tsx";
import { Guardrails } from "#blotter/guardrails.tsx";
import { idempotencyKey } from "#blotter/idempotency-key.ts";
import { OrderEverything } from "#blotter/order-everything.tsx";
import type { ProposalFilters } from "#blotter/order-everything.tsx";
import { PortfolioFilter } from "#blotter/portfolio-filter.tsx";
import { ProposalRow } from "#blotter/proposal-row.tsx";
import { draftOf, keyOf, ticketsOf } from "#blotter/tickets.ts";
import type { Draft } from "#blotter/tickets.ts";
import { useDebounced } from "#format/debounced.ts";
import { plural } from "#format/labels.ts";
import { Pager } from "#format/pager.tsx";
import { valueText } from "#format/value-text.ts";
import { useOrdersChanged } from "#orders/changed.ts";
import { useRun } from "#runs/queries.ts";
import { RunStatusBadge } from "#runs/run-status.tsx";

const pageSize = 50;

/** The columns every model's proposals have, as the API sorts them. */
const lead = [
  { column: "portfolio_id", label: "Portfolio", numeric: false },
  { column: "bond_id", label: "Bond", numeric: false },
  { column: "side", label: "Side", numeric: false },
  { column: "face_usd", label: "Face", numeric: true },
  { column: "limit_price", label: "Limit", numeric: true },
  { column: "net_money_usd", label: "Net money", numeric: true },
  { column: "cost_usd", label: "Cost", numeric: true },
] as const;

const states = { all: "All", ordered: "Ordered", unordered: "Unordered" } as const;

interface BlotterProps {
  readonly spec: ViewSpec;
  readonly run: RunDetail;
}

/** Marks a page's proposals, or takes them off, together. */
function PageCheckbox({
  proposals,
  drafts,
  onChange,
}: {
  readonly proposals: readonly Proposal[];
  readonly drafts: ReadonlyMap<string, Draft>;
  readonly onChange: (drafts: ReadonlyMap<string, Draft>) => void;
}): ReactElement {
  const orderable = proposals.filter((proposal) => proposal.active_order_id === null);
  const chosen = orderable.filter((proposal) => drafts.has(keyOf(proposal))).length;
  return (
    <Checkbox
      aria-label="Order every proposal on this page"
      checked={chosen > 0 && chosen === orderable.length}
      disabled={orderable.length === 0}
      indeterminate={chosen > 0 && chosen < orderable.length}
      onCheckedChange={(checked) => {
        const next = new Map(drafts);
        for (const proposal of orderable) {
          const key = keyOf(proposal);
          if (checked) {
            next.set(key, next.get(key) ?? draftOf(proposal));
          } else {
            next.delete(key);
          }
        }
        onChange(next);
      }}
    />
  );
}

function BlotterTable({ spec, run }: BlotterProps): ReactElement {
  const { blotter } = spec;
  const search = useSearch({ from: "/data/models/$modelId/runs/$runId/blotter" });
  const navigate = useNavigate({ from: "/models/$modelId/runs/$runId/blotter" });
  const { page = 1, portfolio, side, q = "", sort, state = "all" } = search;
  const set = (changes: Partial<typeof search>): void => {
    void navigate({
      replace: true,
      resetScroll: false,
      search: (held) => ({ ...held, page: undefined, ...changes }),
    });
  };
  const [drafts, setDrafts] = useState<ReadonlyMap<string, Draft>>(new Map());
  const settled = useDebounced(q.trim());
  const filters: ProposalFilters = {
    ...(portfolio === undefined ? {} : { portfolio_id: portfolio }),
    ...(side === undefined ? {} : { side }),
    ...(settled === "" ? {} : { search: settled }),
  };
  const shown: DownloadProposalsParams = {
    ...filters,
    order_state: state,
    ...(sort === undefined ? {} : { sort }),
  };
  const proposals = useListProposals(
    run.id,
    { ...shown, limit: pageSize, offset: (page - 1) * pageSize },
    { query: { placeholderData: keepPreviousData } },
  );
  const open = useListProposals(
    run.id,
    { ...filters, limit: 1, order_state: "unordered" },
    { query: { placeholderData: keepPreviousData } },
  );
  const ordersChanged = useOrdersChanged();
  const press = useOnePress(getCreateOrdersMutationKey());
  const send = useCreateOrders({
    mutation: {
      meta: { errorToast: false },
      onSuccess: ({ data: receipt }) => {
        setDrafts(new Map());
        toast.add({
          description: `Batch ${String(receipt.batch_id)}, ${valueText(receipt.est_net_usd, { decimals: 0, kind: "currency", signed: true })} of estimated net cash.`,
          title: `${String(receipt.ticket_count)} ${plural("order", receipt.ticket_count)} placed`,
          type: "success",
        });
        void ordersChanged();
      },
    },
  });
  const batch = [...drafts.values()];
  const heading = (column: string, label: string, numeric: boolean): ReactElement => {
    const sorted: SortDirection | undefined =
      sort === column ? "ascending" : sort === `-${column}` ? "descending" : undefined;
    return (
      <TableHead
        key={column}
        onSort={(direction) => {
          set({ sort: direction === "descending" ? `-${column}` : column });
        }}
        sorted={sorted}
        {...(numeric ? { variant: "numeric" as const } : {})}
      >
        {label}
      </TableHead>
    );
  };
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <SearchInput
          aria-label="Search proposals"
          className="w-72"
          onValueChange={(text) => {
            set({ q: text === "" ? undefined : text });
          }}
          placeholder="Portfolio, bond or issuer"
          size="sm"
          value={q}
        />
        <PortfolioFilter
          noun={spec.portfolio_noun ?? "portfolio"}
          onChange={(chosen) => {
            set({ portfolio: chosen });
          }}
          runId={run.id}
          value={portfolio}
        />
        {blotter.allowed_sides.length > 1 ? (
          <ToggleGroup
            aria-label="Side"
            onValueChange={(chosen: Side | "all" | null) => {
              if (chosen !== null) {
                set({ side: chosen === "all" ? undefined : chosen });
              }
            }}
            size="sm"
            spacing={0}
            value={side ?? "all"}
            variant="outline"
          >
            <ToggleGroupItem value="all">Both sides</ToggleGroupItem>
            {blotter.allowed_sides.map((each) => (
              <ToggleGroupItem key={each} value={each}>
                {each}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        ) : null}
        <ToggleGroup
          aria-label="Whether it is ordered"
          onValueChange={(chosen) => {
            if (chosen !== null) {
              set({ state: chosen === "all" ? undefined : chosen });
            }
          }}
          size="sm"
          spacing={0}
          value={state}
          variant="outline"
        >
          {(["all", "unordered", "ordered"] as const).map((each) => (
            <ToggleGroupItem key={each} value={each}>
              {states[each]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <span className="ml-auto">
          <ButtonLink
            render={
              <a
                aria-label="Export CSV of these proposals"
                download
                href={proposalsCsvHref(run.id, shown)}
              />
            }
            size="sm"
            variant="outline"
          >
            <DownloadIcon data-icon="inline-start" />
            Export CSV
          </ButtonLink>
        </span>
      </div>
      <QueryState
        className="min-h-0 flex-1"
        emptyDescription="Try another filter, or a shorter search."
        emptyTitle="No proposals match"
        isEmpty={({ items }) => items.length === 0}
        query={proposals}
      >
        {(found) => (
          <>
            <div className="min-h-60 flex-1 overflow-auto rounded-md border border-border bg-card">
              <Table density="condensed">
                <TableHeader>
                  <TableRow>
                    <TableHead>
                      <PageCheckbox drafts={drafts} onChange={setDrafts} proposals={found.items} />
                    </TableHead>
                    {lead.map(({ column, label, numeric }) => heading(column, label, numeric))}
                    {blotter.extra_columns.map(({ column, label }) =>
                      heading(column, label, typeof found.items[0]?.extra[column] === "number"),
                    )}
                    <TableHead>Rules</TableHead>
                    <TableHead>Order</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {found.items.map((proposal) => (
                    <ProposalRow
                      draft={drafts.get(keyOf(proposal))}
                      key={keyOf(proposal)}
                      onDraft={(changed, draft) => {
                        setDrafts((held) => {
                          const next = new Map(held);
                          if (draft === undefined) {
                            next.delete(keyOf(changed));
                          } else {
                            next.set(keyOf(changed), draft);
                          }
                          return next;
                        });
                      }}
                      proposal={proposal}
                      spec={spec}
                    />
                  ))}
                </TableBody>
              </Table>
            </div>
            <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-muted-foreground">
              <Pager
                count={found.filtered_count}
                noun="proposals"
                onPage={(next) => {
                  set({ page: next });
                }}
                page={page}
                pageSize={pageSize}
              />
              <span>
                Buys <Num decimals={0} value={found.buy_face_usd} />
              </span>
              <span>
                Sells <Num decimals={0} value={found.sell_face_usd} />
              </span>
              <span>
                Net cash{" "}
                {valueText(found.est_net_usd, { decimals: 0, kind: "currency", signed: true })}
              </span>
              <span>Cost {valueText(found.est_cost_usd, { decimals: 0, kind: "currency" })}</span>
            </div>
          </>
        )}
      </QueryState>
      <BatchRefused
        error={send.error}
        onDismiss={() => {
          send.reset();
        }}
        tickets={send.variables?.data.tickets ?? []}
      />
      <BatchBar
        blotter={blotter}
        drafts={batch}
        everything={<OrderEverything filters={filters} open={open.data?.data} runId={run.id} />}
        onClear={() => {
          setDrafts(new Map());
          send.reset();
        }}
        onSend={() => {
          press(() => {
            send.mutate({
              data: {
                // Each press is an attempt of its own; the key keeps a retried request from ordering twice.
                idempotency_key: idempotencyKey(),
                run_id: run.id,
                tickets: ticketsOf(batch),
              },
            });
          });
        }}
        pending={send.isPending}
      />
    </>
  );
}

function BlotterPage(): ReactElement {
  const { modelId, runId } = useParams({ from: "/data/models/$modelId/runs/$runId/blotter" });
  const model = useGetModel(modelId);
  const run = useRun(runId);
  const spec = model.data?.data.view_spec;
  const detail = run.data?.data;
  return (
    <Page
      actions={
        <ButtonLink
          render={<Link params={{ modelId, runId }} to="/models/$modelId/runs/$runId" />}
          variant="outline"
        >
          Open workspace
        </ButtonLink>
      }
      layout="fill"
      meta={
        detail === undefined ? undefined : (
          <>
            <span className="text-sm text-muted-foreground">
              {detail.code}, {detail.label}
            </span>
            <RunStatusBadge status={detail.status} />
          </>
        )
      }
      title={spec === undefined ? "Blotter" : `${spec.short_title} blotter`}
    >
      <QueryState className="min-h-0 flex-1" query={model}>
        {({ view_spec: held }) => (
          <QueryState className="min-h-0 flex-1" query={run}>
            {(loaded) =>
              loaded.has_results ? (
                <>
                  <Guardrails blotter={held.blotter} run={loaded} />
                  <BlotterTable run={loaded} spec={held} />
                </>
              ) : (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>No proposals yet</EmptyTitle>
                    <EmptyDescription>
                      {loaded.code} is {loaded.status.toLowerCase()}. Its proposals come once it is
                      solved.
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              )
            }
          </QueryState>
        )}
      </QueryState>
    </Page>
  );
}

export { BlotterPage };
