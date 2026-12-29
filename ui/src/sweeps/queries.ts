/* The sweeps' queries: one followed until it is solved, and a model's, newest first. */

import { useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import { useGetSweep, useListSweeps } from "#api/client.ts";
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

/** Marks everything that shows a sweep as out of date: the lists, and each sweep, whose points name the runs they
 * became. A query's key starts with its path. */
function useSweepsChanged(): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({
      predicate: ({ queryKey: [path] }) =>
        typeof path === "string" && /^\/sweeps(?:$|\/)/u.test(path),
    });
  };
}

export { useModelSweeps, useSweep, useSweepsChanged };
