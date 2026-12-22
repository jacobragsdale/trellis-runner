/* The sweeps' queries: one followed until it is solved, and a model's, newest first. */

import { useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import { getListSweepsQueryKey, useGetSweep, useListSweeps } from "#api/client.ts";
import type {
  GetSweepQueryError,
  GetSweepQueryResult,
  ListSweepsQueryError,
  ListSweepsQueryResult,
} from "#api/client.ts";
import { isActive, listInterval, pollInterval } from "#runs/active.ts";

const listed = 100;

function useSweep(sweepId: number): UseQueryResult<GetSweepQueryResult, GetSweepQueryError> {
  const sweep = useGetSweep(sweepId, {
    query: {
      refetchInterval: ({ state }) => (isActive(state.data?.data.status) ? pollInterval : false),
    },
  });
  return sweep;
}

function useModelSweeps(
  modelId: string,
): UseQueryResult<ListSweepsQueryResult, ListSweepsQueryError> {
  const sweeps = useListSweeps(
    { limit: listed, model_id: modelId },
    {
      query: {
        refetchInterval: ({ state }) =>
          state.data?.data.items.some(({ status }) => isActive(status)) === true
            ? listInterval
            : false,
      },
    },
  );
  return sweeps;
}

/** Marks the lists of sweeps as out of date. */
function useSweepsChanged(): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: getListSweepsQueryKey() });
  };
}

export { useModelSweeps, useSweep, useSweepsChanged };
