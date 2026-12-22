/* A press sends one call. A button learns that its call is under way only once the page has drawn again, and a double
 * click is faster than that: it would send a batch, or start a run, twice. */

import { useQueryClient } from "@tanstack/react-query";
import type { MutationKey } from "@tanstack/react-query";

/** Sends a call unless one of the same key is under way, which the query client knows from the moment it is sent. */
function useOnePress(mutationKey: MutationKey): (send: () => void) => void {
  const queryClient = useQueryClient();
  return (send) => {
    if (queryClient.isMutating({ mutationKey }) === 0) {
      send();
    }
  };
}

export { useOnePress };
