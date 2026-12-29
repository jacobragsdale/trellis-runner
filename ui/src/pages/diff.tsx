/* Two runs of a model against each other: what was asked differently, and what came of it. */

import {
  ButtonLink,
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Page,
  QueryState,
} from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useGetDiff, prepareDiff, useGetModel } from "#api/client.ts";
import type { RunSummary, ViewSpec } from "#api/client.ts";
import { BreakdownChart } from "#diff/breakdown-chart.tsx";
import { KpiMoves } from "#diff/kpi-moves.tsx";
import { pairOf } from "#diff/pair.ts";
import { ParamMoves } from "#diff/param-moves.tsx";
import { RunPair } from "#diff/run-pair.tsx";
import { TradesGrid } from "#diff/trades-grid.tsx";
import { Mismatch, Transitions } from "#diff/transitions.tsx";
import { solvedRuns, useModelRuns } from "#runs/queries.ts";

function Comparison({
  spec,
  base,
  compare,
}: {
  readonly spec: ViewSpec;
  readonly base: number;
  readonly compare: number;
}): ReactElement {
  // The trades come as Arrow, so the page of them that comes with the comparison is as short as it can be.
  const params = { base_run_id: base, compare_run_id: compare, limit: 1 };
  const diff = useGetDiff(params, {
    query: {
      queryFn: ({ signal }) => prepareDiff(params, { signal }),
      placeholderData: keepPreviousData,
    },
  });
  const noun = spec.portfolio_noun ?? "portfolio";
  return (
    <QueryState query={diff}>
      {(found) => {
        const runs = { base: found.base_run, compare: found.compare_run };
        const pair = `${String(runs.base.id)} ${String(runs.compare.id)}`;
        return (
          <div className="flex flex-col gap-4">
            <Mismatch {...runs} noun={noun} transitions={found.portfolio_transitions} />
            <KpiMoves diffs={found.kpi_diffs} />
            <div className="grid gap-4 xl:grid-cols-2">
              <ParamMoves {...runs} diffs={found.param_diffs} spec={spec} />
              <Transitions {...runs} noun={noun} transitions={found.portfolio_transitions} />
            </div>
            <BreakdownChart {...runs} key={`breakdown ${pair}`} spec={spec} />
            <TradesGrid
              {...runs}
              key={`trades ${pair}`}
              spec={spec}
              summary={found.trade_diff_summary}
            />
          </div>
        );
      }}
    </QueryState>
  );
}

function TooFew({ modelId }: { readonly modelId: string }): ReactElement {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>Two solved runs are needed</EmptyTitle>
        <EmptyDescription>
          Solve the model again with other params, and this page shows what they changed.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <ButtonLink
          render={<Link params={{ modelId }} search={{ launch: "replay" }} to="/models/$modelId" />}
        >
          Replay the latest run
        </ButtonLink>
      </EmptyContent>
    </Empty>
  );
}

function DiffBody({
  spec,
  runs,
}: {
  readonly spec: ViewSpec;
  readonly runs: readonly RunSummary[];
}): ReactElement {
  const wanted = useSearch({ from: "/data/models/$modelId/diff" });
  const navigate = useNavigate({ from: "/models/$modelId/diff" });
  const pair = pairOf(solvedRuns(runs), wanted);
  if (pair === undefined) {
    return <TooFew modelId={spec.model_id} />;
  }
  return (
    <div className="flex flex-col gap-4">
      <RunPair
        {...pair}
        onChange={(next) => {
          void navigate({ replace: true, resetScroll: false, search: next });
        }}
        runs={solvedRuns(runs)}
      />
      {pair.base === pair.compare ? (
        <p className="text-sm text-muted-foreground">
          These are the same run. Choose another to compare it with.
        </p>
      ) : (
        <Comparison {...pair} spec={spec} />
      )}
    </div>
  );
}

function DiffPage(): ReactElement {
  const { modelId } = useParams({ from: "/data/models/$modelId/diff" });
  const model = useGetModel(modelId);
  const runs = useModelRuns(modelId);
  const spec = model.data?.data.view_spec;
  return (
    <Page
      actions={
        <ButtonLink render={<Link params={{ modelId }} to="/models/$modelId" />} variant="outline">
          Open workspace
        </ButtonLink>
      }
      description="What the params changed: the headline numbers, who was accepted, and every trade."
      title={spec === undefined ? "Compare runs" : `Compare ${spec.short_title} runs`}
    >
      <QueryState query={model}>
        {({ view_spec: held }) => (
          <QueryState isEmpty={() => false} query={runs}>
            {({ items }) => <DiffBody runs={items} spec={held} />}
          </QueryState>
        )}
      </QueryState>
    </Page>
  );
}

export { DiffPage };
