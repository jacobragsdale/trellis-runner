/* What an order changes: the orders, the proposals it covers, and each run's count of them. */

import { useQueryClient } from "@tanstack/react-query";

/** Marks everything that shows an order as out of date. A query's key starts with its path. */
function useOrdersChanged(): () => Promise<void> {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({
      predicate: ({ queryKey: [path] }) =>
        typeof path === "string" && /^\/(?:models|orders|runs)(?:$|\/)/u.test(path),
    });
  };
}

export { useOrdersChanged };
