/* A release check, followed while its Job runs, and what every answer to it brings up to date. */

import { useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  getGetReleaseCheckQueryKey,
  getListReleaseChecksQueryKey,
  useGetReleaseCheck,
  useGetTrial,
  useListReleaseChecks,
} from "#api/client.ts";
import type {
  GetReleaseCheckQueryError,
  GetReleaseCheckQueryResult,
  GetTrialQueryError,
  GetTrialQueryResult,
  ListReleaseChecksQueryError,
  ListReleaseChecksQueryResult,
} from "#api/client.ts";
import { isActive, listInterval, pollInterval } from "#runs/active.ts";

function useReleaseChecks(): UseQueryResult<
  ListReleaseChecksQueryResult,
  ListReleaseChecksQueryError
> {
  const checks = useListReleaseChecks({
    query: {
      refetchInterval: ({ state }) =>
        state.data?.data.items.some(({ status }) => isActive(status)) === true
          ? listInterval
          : false,
    },
  });
  return checks;
}

function useReleaseCheck(
  checkId: number,
): UseQueryResult<GetReleaseCheckQueryResult, GetReleaseCheckQueryError> {
  const check = useGetReleaseCheck(checkId, {
    query: {
      refetchInterval: ({ state }) => (isActive(state.data?.data.status) ? pollInterval : false),
    },
  });
  return check;
}

function useTrial(
  checkId: number,
  trialId: number,
): UseQueryResult<GetTrialQueryResult, GetTrialQueryError> {
  const trial = useGetTrial(checkId, trialId, {
    query: {
      refetchInterval: ({ state }) => (isActive(state.data?.data.status) ? pollInterval : false),
    },
  });
  return trial;
}

/** Marks the check, and the list that shows its verdict, as out of date. */
function useCheckChanged(checkId: number): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all(
      [getGetReleaseCheckQueryKey(checkId), getListReleaseChecksQueryKey()].map(async (queryKey) =>
        queryClient.invalidateQueries({ exact: true, queryKey }),
      ),
    );
  };
}

export { useCheckChanged, useReleaseCheck, useReleaseChecks, useTrial };
