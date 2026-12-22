/* A model's sweeps: the form that starts one, and those already solved. */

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
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useGetModel } from "#api/client.ts";
import { solvedRuns, useModelRuns } from "#runs/queries.ts";
import { PastSweeps } from "#sweeps/past-sweeps.tsx";
import { useModelSweeps } from "#sweeps/queries.ts";
import { SweepForm } from "#sweeps/sweep-form.tsx";

function SweepsPage(): ReactElement {
  const { modelId } = useParams({ from: "/data/models/$modelId/sweeps/" });
  const { base } = useSearch({ from: "/data/models/$modelId/sweeps/" });
  const navigate = useNavigate({ from: "/models/$modelId/sweeps" });
  const model = useGetModel(modelId);
  const runs = useModelRuns(modelId);
  const sweeps = useModelSweeps(modelId);
  const spec = model.data?.data.view_spec;
  return (
    <Page
      actions={
        <ButtonLink render={<Link params={{ modelId }} to="/models/$modelId" />} variant="outline">
          Open workspace
        </ButtonLink>
      }
      description={spec?.sweep.reading}
      title={spec === undefined ? "Sweeps" : `${spec.short_title} sweeps`}
    >
      <QueryState query={model}>
        {({ view_spec: held }) => (
          <QueryState isEmpty={() => false} query={runs}>
            {({ items }) => {
              const solved = solvedRuns(items);
              return solved.length === 0 ? (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>No run to sweep from</EmptyTitle>
                    <EmptyDescription>
                      A sweep solves a saved run&apos;s inputs again, so it needs one.
                    </EmptyDescription>
                  </EmptyHeader>
                  <EmptyContent>
                    <ButtonLink
                      render={
                        <Link
                          params={{ modelId }}
                          search={{ launch: "new" }}
                          to="/models/$modelId"
                        />
                      }
                    >
                      Start a run
                    </ButtonLink>
                  </EmptyContent>
                </Empty>
              ) : (
                <SweepForm
                  baseId={base}
                  onBase={(runId) => {
                    void navigate({ replace: true, resetScroll: false, search: { base: runId } });
                  }}
                  runs={solved}
                  spec={held}
                />
              );
            }}
          </QueryState>
        )}
      </QueryState>
      <QueryState isEmpty={() => false} query={sweeps}>
        {({ items }) => <PastSweeps runs={runs.data?.data.items ?? []} sweeps={items} />}
      </QueryState>
    </Page>
  );
}

export { SweepsPage };
