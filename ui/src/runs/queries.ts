/* The queries of runs that several pages share: one run followed until it is solved, and a model's runs. */

import { useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import {
  getListModelsQueryKey,
  getListOrdersQueryKey,
  getListRunsQueryKey,
  useGetRun,
  useListRuns,
} from "#api/client.ts";
import type {
  GetRunQueryError,
  GetRunQueryResult,
  ListRunsQueryError,
  ListRunsQueryResult,
  RunSummary,
} from "#api/client.ts";

import { isActive, listInterval, pollInterval } from "./active.ts";

/** How many of a model's runs its pickers offer, newest first: the most the API sends at once. */
const pickable = 200;

/** Marks every list a new or changed run shows in as out of date. A list's key is its path, then its filters, so the
 * path alone names it under any. */
function useRunsChanged(): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all(
      [getListRunsQueryKey(), getListModelsQueryKey(), getListOrdersQueryKey()].map(
        async (queryKey) => queryClient.invalidateQueries({ queryKey }),
      ),
    );
  };
}

/** A run, asked after until it is solved. Once it is, the lists that show it are asked again. */
function useRun(runId: number): UseQueryResult<GetRunQueryResult, GetRunQueryError> {
  const run = useGetRun(runId, {
    query: {
      refetchInterval: ({ state }) => (isActive(state.data?.data.status) ? pollInterval : false),
    },
  });
  const status = run.data?.data.status;
  const queryClient = useQueryClient();
  const waited = useRef(false);
  useEffect(() => {
    if (isActive(status)) {
      waited.current = true;
    } else if (status !== undefined && waited.current) {
      waited.current = false;
      for (const queryKey of [getListRunsQueryKey(), getListModelsQueryKey()]) {
        // A list that cannot be asked again shows its own error where it is shown.
        void queryClient.invalidateQueries({ queryKey });
      }
    }
  }, [queryClient, status]);
  return run;
}

/** A model's runs, newest first, asked again while one is under way. */
function useModelRuns(modelId: string): UseQueryResult<ListRunsQueryResult, ListRunsQueryError> {
  const runs = useListRuns(
    { limit: pickable, model_id: modelId },
    {
      query: {
        refetchInterval: ({ state }) =>
          state.data?.data.items.some(({ status }) => isActive(status)) === true
            ? listInterval
            : false,
      },
    },
  );
  return runs;
}

/** The runs whose tables can be read, of those given. */
function solvedRuns(runs: readonly RunSummary[]): readonly RunSummary[] {
  return runs.filter((run) => run.has_results);
}

export { solvedRuns, useModelRuns, useRun, useRunsChanged };
