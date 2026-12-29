/* Keeps the tables of the tabs a user has opened in the engine while they stay on the run. Parallax drops a table once
 * no component shows it, so without this a tab opened again would load again. */

import type { ReactElement } from "react";

import { useRunDataset } from "./run-dataset.ts";

function HeldDataset({
  runId,
  dataset,
}: {
  readonly runId: number;
  readonly dataset: string;
}): null {
  useRunDataset(runId, dataset);
  return null;
}

function HeldDatasets({
  runId,
  datasets,
}: {
  readonly runId: number;
  readonly datasets: readonly string[];
}): ReactElement {
  return (
    <>
      {datasets.map((dataset) => (
        <HeldDataset dataset={dataset} key={dataset} runId={runId} />
      ))}
    </>
  );
}

export { HeldDatasets };
