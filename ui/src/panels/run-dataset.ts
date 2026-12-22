/* A run's analysis tables, in Parallax's engine. Every panel over the same table shares one load, by its name: a
 * finished run's tables never change, so its id and the table's name are all that tell one from another. */

import { arrowResponse } from "@basis/ui";
import { useDataset } from "@basis/ui/analytics";
import type { Dataset, DatasetSource } from "@basis/ui/analytics";

import { getGetAnalysisUrl, getGetDiffAnalysisUrl } from "#api/client.ts";
import type { GetDiffAnalysisParams } from "#api/client.ts";

/** Each table's source, by the table's name. Parallax takes two sources for two tables, so the panels over one must
 * all give it the same function. */
const sources = new Map<string, DatasetSource>();

function sourceOf(name: string, url: string): DatasetSource {
  const held = sources.get(name);
  if (held !== undefined) {
    return held;
  }
  const source: DatasetSource = async (load) => arrowResponse(url, load);
  sources.set(name, source);
  return source;
}

function useRunDataset(runId: number, dataset: string): Dataset {
  const name = `run-${String(runId)}-${dataset}`;
  return useDataset(name, sourceOf(name, getGetAnalysisUrl(runId, dataset)));
}

/** A comparison's table: the breakdown, or every trade of either run. */
function useDiffDataset(params: GetDiffAnalysisParams): Dataset {
  const { base_run_id: base, compare_run_id: compare, kind } = params;
  const name = `diff-${String(base)}-${String(compare)}-${kind}`;
  return useDataset(name, sourceOf(name, getGetDiffAnalysisUrl(params)));
}

export { useDiffDataset, useRunDataset };
