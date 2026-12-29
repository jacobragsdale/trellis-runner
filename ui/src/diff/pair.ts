/* Which two runs to compare when the address names one of them, or neither. */

import type { RunSummary } from "#api/client.ts";

interface Pair {
  readonly base: number;
  readonly compare: number;
}

/** The runs named, with any that is missing made up from the latest: the newest against the one before it. `runs` is
 * newest first. Undefined when there are not two. */
function pairOf(
  runs: readonly Pick<RunSummary, "id">[],
  { base, compare }: { readonly base?: number | undefined; readonly compare?: number | undefined },
): Pair | undefined {
  if (base !== undefined && compare !== undefined) {
    return { base, compare };
  }
  const newest = compare ?? runs.find(({ id }) => id !== base)?.id;
  // The run before the one compared is what it was most likely changed from; the oldest has only later ones.
  const before =
    base ??
    runs.find(({ id }) => newest !== undefined && id < newest)?.id ??
    runs.find(({ id }) => id !== newest)?.id;
  return newest === undefined || before === undefined
    ? undefined
    : { base: before, compare: newest };
}

export { pairOf };
