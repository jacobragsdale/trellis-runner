/* One sweep: followed while it is solved, then its frontier and its table. */

import {
  Alert,
  AlertDescription,
  AlertTitle,
  ButtonLink,
  ErrorAlert,
  OctagonXIcon,
  Page,
  QueryState,
  RelativeTime,
  Spinner,
  TextLink,
} from "@basis/ui";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { runnerMode, submissionHeaders } from "#runner.ts";
import type { PromoteSweepPointMutationVariables } from "#api/client.ts";
import { createRun, getPromoteSweepPointMutationKey, usePromoteSweepPoint } from "#api/client.ts";
import type { SweepDetail } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { plural, runCode } from "#format/labels.ts";
import { isActive } from "#runs/active.ts";
import { useRunsChanged } from "#runs/queries.ts";
import { SweepStatusBadge } from "#runs/run-status.tsx";
import { FrontierChart } from "#sweeps/frontier-chart.tsx";
import { PointsTable } from "#sweeps/points-table.tsx";
import { useSweep, useSweepsChanged } from "#sweeps/queries.ts";

function Pending({ sweep }: { readonly sweep: SweepDetail }): ReactElement {
  return (
    <Alert variant="info">
      <AlertTitle>
        <span className="flex items-center gap-2">
          <Spinner aria-hidden="true" />
          {sweep.status === "Queued"
            ? "Waiting its turn. The studio solves one run at a time."
            : `Solving ${String(sweep.variant_count)} ${plural("variant", sweep.variant_count)}`}
        </span>
      </AlertTitle>
      <AlertDescription>
        <span className="text-xs">
          {sweep.variants.map(({ label }) => label).join(" · ")}. Asked for{" "}
          <RelativeTime value={sweep.created_at} />.
        </span>
      </AlertDescription>
    </Alert>
  );
}

function Solved({ sweep }: { readonly sweep: SweepDetail }): ReactElement {
  const [chosen, setChosen] = useState<string | null>(null);
  const navigate = useNavigate();
  const runsChanged = useRunsChanged();
  const sweepsChanged = useSweepsChanged();
  const press = useOnePress(getPromoteSweepPointMutationKey());
  const promote = usePromoteSweepPoint({
    mutation: {
      ...(runnerMode
        ? {
            mutationFn: (input: PromoteSweepPointMutationVariables) =>
              createRun(
                {
                  model_id: sweep.model_id,
                  replay_from_run_id: sweep.base_run_id,
                  params: sweep.points[input.variantIndex]?.params ?? {},
                  label: "Sweep " + String(sweep.id) + " point " + String(input.variantIndex + 1),
                },
                submissionHeaders(input),
              ),
          }
        : {}),
      meta: { errorToast: false },
      onSuccess: async ({ data: receipt }) => {
        void runsChanged();
        void sweepsChanged();
        await navigate({
          params: { modelId: receipt.model_id, runId: receipt.id },
          to: "/models/$modelId/runs/$runId",
        });
      },
    },
  });
  return (
    <div className="flex flex-col gap-4">
      <FrontierChart onSelect={setChosen} sweep={sweep} />
      <ErrorAlert error={promote.error} />
      <PointsTable
        chosen={chosen}
        onPromote={(variantIndex) => {
          press(() => {
            promote.mutate({ sweepId: sweep.id, variantIndex });
          });
        }}
        promoting={promote.isPending ? promote.variables.variantIndex : undefined}
        sweep={sweep}
      />
    </div>
  );
}

function SweepPage(): ReactElement {
  const { modelId, sweepId } = useParams({ from: "/data/models/$modelId/sweeps/$sweepId" });
  const query = useSweep(sweepId);
  const sweep = query.data?.data;
  return (
    <Page
      actions={
        <ButtonLink
          render={
            <Link
              params={{ modelId }}
              search={{ base: sweep?.base_run_id }}
              to="/models/$modelId/sweeps"
            />
          }
          variant="outline"
        >
          New sweep
        </ButtonLink>
      }
      description={
        sweep === undefined ? undefined : (
          <>
            {sweep.mode === "grid"
              ? `${sweep.param_label ?? "One param"} over ${String(sweep.variant_count)} values`
              : `${String(sweep.variant_count)} ${plural("preset", sweep.variant_count)}`}
            , from{" "}
            <TextLink
              render={
                <Link
                  params={{ modelId, runId: sweep.base_run_id }}
                  to="/models/$modelId/runs/$runId"
                />
              }
            >
              {runCode(sweep.base_run_id)}
            </TextLink>
          </>
        )
      }
      meta={sweep === undefined ? undefined : <SweepStatusBadge status={sweep.status} />}
      title={`Sweep ${String(sweepId)}`}
    >
      <QueryState query={query}>
        {(held) =>
          isActive(held.status) ? (
            <Pending sweep={held} />
          ) : held.status === "Failed" ? (
            <Alert variant="destructive">
              <OctagonXIcon />
              <AlertTitle>The sweep failed</AlertTitle>
              <AlertDescription>{held.message}</AlertDescription>
            </Alert>
          ) : (
            <Solved sweep={held} />
          )
        }
      </QueryState>
    </Page>
  );
}

export { SweepPage };
