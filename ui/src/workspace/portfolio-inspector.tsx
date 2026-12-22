/* How each portfolio of a run ended: accepted, turned down by the model's rules, or met by a fault in its code. The API
 * searches, sorts and pages, so a book of a thousand reads as fast as one of ten. */

import {
  Badge,
  ButtonLink,
  Num,
  QueryState,
  SearchInput,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  ToggleGroup,
  ToggleGroupItem,
} from "@basis/ui";
import type { SortDirection } from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { useListRunPortfolios } from "#api/client.ts";
import type {
  KpiSpec,
  PortfolioResult,
  PortfolioStatus,
  RunDetail,
  ViewSpec,
} from "#api/client.ts";
import { useDebounced } from "#format/debounced.ts";
import { Figure } from "#format/figure.tsx";
import { plural, portfolioLabels, portfolioTones } from "#format/labels.ts";
import { Pager } from "#format/pager.tsx";
import { missing, valueText } from "#format/value-text.ts";

const pageSize = 50;

/** How many of the model's metrics the table has room for. */
const shownMetrics = 4;

type Shown = PortfolioStatus | "all";

/** The column the rows are in order of, as the API's `sort` names it: a `-` before it for the largest first. */
interface Order {
  readonly column: string;
  readonly direction: SortDirection;
}

function sortOf({ column, direction }: Order): string {
  return direction === "descending" ? `-${column}` : column;
}

/** The metrics each portfolio reports that the spec heads the run with. */
function metricsOf(spec: ViewSpec): readonly KpiSpec[] {
  return spec.kpis.filter(({ source = "metrics" }) => source === "metrics").slice(0, shownMetrics);
}

function Result({
  spec,
  run,
  result,
}: {
  readonly spec: ViewSpec;
  readonly run: RunDetail;
  readonly result: PortfolioResult;
}): ReactElement {
  return (
    <TableRow>
      <TableCell>
        <span className="font-medium">{result.portfolio_id}</span>
      </TableCell>
      <TableCell>
        <Badge dot variant={portfolioTones[result.status]}>
          {portfolioLabels[result.status]}
        </Badge>
      </TableCell>
      {metricsOf(spec).map((metric) => (
        <TableCell key={metric.key} variant="numeric">
          <Figure format={metric.format} value={result.metrics[metric.key]} />
        </TableCell>
      ))}
      <TableCell variant="numeric">
        {result.proposal_count === 0 ? (
          <span className="text-muted-foreground">{missing}</span>
        ) : (
          <ButtonLink
            render={
              <Link
                params={{ modelId: run.model_id, runId: run.id }}
                search={{ portfolio: result.portfolio_id }}
                to="/models/$modelId/runs/$runId/blotter"
              />
            }
            size="xs"
            variant="link"
          >
            <Num value={result.proposal_count} />
          </ButtonLink>
        )}
      </TableCell>
      <TableCell className="max-w-md" variant="prose">
        {result.reasons.length === 0 ? (
          <span className="text-muted-foreground">{missing}</span>
        ) : (
          result.reasons.map((reason) => (
            <p className="text-xs" key={reason}>
              {reason}
            </p>
          ))
        )}
      </TableCell>
    </TableRow>
  );
}

interface InspectorProps {
  readonly spec: ViewSpec;
  readonly run: RunDetail;
  readonly initial: Shown;
}

function Inspector({ spec, run, initial }: InspectorProps): ReactElement {
  const [status, setStatus] = useState<Shown>(initial);
  const [search, setSearch] = useState("");
  const [order, setOrder] = useState<Order>({ column: "portfolio_id", direction: "ascending" });
  const [page, setPage] = useState(1);
  const settled = useDebounced(search.trim());
  const results = useListRunPortfolios(
    run.id,
    {
      limit: pageSize,
      offset: (page - 1) * pageSize,
      sort: sortOf(order),
      ...(settled === "" ? {} : { search: settled }),
      ...(status === "all" ? {} : { status }),
    },
    { query: { placeholderData: keepPreviousData } },
  );
  const heading = (column: string, label: string, numeric: boolean): ReactElement => (
    <TableHead
      key={column}
      onSort={(direction) => {
        setOrder({ column, direction });
        setPage(1);
      }}
      sorted={order.column === column ? order.direction : undefined}
      {...(numeric ? { variant: "numeric" as const } : {})}
    >
      {label}
    </TableHead>
  );
  const counts: Readonly<Record<Shown, number>> = {
    accepted: run.accepted_count,
    all: run.portfolio_count,
    fault: run.fault_count,
    rejected: run.rejected_count,
  };
  const nouns = plural(spec.portfolio_noun ?? "portfolio", 2);
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 px-4 pb-4">
      <div className="flex flex-wrap items-center gap-3">
        <ToggleGroup
          aria-label="How it ended"
          onValueChange={(value) => {
            if (value !== null) {
              setStatus(value);
              setPage(1);
            }
          }}
          size="sm"
          value={status}
          variant="outline"
        >
          {(["all", "accepted", "rejected", "fault"] as const).map((each) => (
            <ToggleGroupItem key={each} value={each}>
              {each === "all" ? "All" : portfolioLabels[each]} (
              {valueText(counts[each], { kind: "integer" })})
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <SearchInput
          aria-label={`Search ${nouns} and reasons`}
          className="w-64"
          focusKey={null}
          onValueChange={(text) => {
            setSearch(text);
            setPage(1);
          }}
          placeholder="Name or reason"
          size="sm"
          value={search}
        />
      </div>
      <QueryState
        emptyDescription="Try another status, or a shorter search."
        emptyTitle={`No ${nouns} match`}
        isEmpty={({ items }) => items.length === 0}
        query={results}
      >
        {({ items, filtered_count: count }) => (
          <>
            <div className="min-h-0 flex-1 overflow-auto rounded-md border border-border">
              <Table density="condensed" striped>
                <TableHeader>
                  <TableRow>
                    {heading("portfolio_id", "Portfolio", false)}
                    {heading("status", "Status", false)}
                    {metricsOf(spec).map(({ key, label }) => heading(key, label, true))}
                    {heading("proposal_count", "Proposals", true)}
                    <TableHead>Why it was turned down</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((result) => (
                    <Result key={result.portfolio_id} result={result} run={run} spec={spec} />
                  ))}
                </TableBody>
              </Table>
            </div>
            <Pager count={count} noun={nouns} onPage={setPage} page={page} pageSize={pageSize} />
          </>
        )}
      </QueryState>
    </div>
  );
}

interface PortfolioInspectorProps {
  readonly spec: ViewSpec;
  readonly run: RunDetail;
  /** The status it opens on; it is closed without one. */
  readonly opened: Shown | undefined;
  readonly onClose: () => void;
}

function PortfolioInspector({ spec, run, opened, onClose }: PortfolioInspectorProps): ReactElement {
  return (
    <Sheet
      onOpenChange={(open) => {
        if (!open) {
          onClose();
        }
      }}
      open={opened !== undefined}
    >
      <SheetContent className="data-[side=right]:w-full data-[side=right]:sm:max-w-5xl">
        <SheetHeader>
          <SheetTitle>
            {run.code}, {spec.portfolio_noun} by {spec.portfolio_noun}
          </SheetTitle>
          <SheetDescription>
            A rejection is the model&apos;s rules deciding. A fault is its code failing.
          </SheetDescription>
        </SheetHeader>
        {opened === undefined ? null : (
          <Inspector initial={opened} key={`${String(run.id)} ${opened}`} run={run} spec={spec} />
        )}
      </SheetContent>
    </Sheet>
  );
}

export { PortfolioInspector };
export type { Shown };
