/* Runs and sweeps still being solved, which the page asks about until they are not. The API solves one at a time and
 * holds eight in its queue. */

import type { RunStatus, SweepStatus } from "#api/client.ts";

/** How often a page asks after what it is waiting for, in milliseconds. */
const pollInterval = 750;

/** How often a list of runs asks again while one of them is under way. */
const listInterval = 2_000;

function isActive(status: RunStatus | SweepStatus | undefined): boolean {
  return status === "Cancelling" || status === "Queued" || status === "Running";
}

export { isActive, listInterval, pollInterval };
