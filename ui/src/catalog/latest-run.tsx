/* A model's latest run in the catalogue: how it ended, and the three numbers its spec leads with. */

import { Num, RelativeTime, TextLink } from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { ModelEntry, RunSummary } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
import { plural } from "#format/labels.ts";
import { RunStatusDot } from "#runs/run-status.tsx";

/** How many headline numbers a card leads with. */
const leading = 3;

function LatestRun({
  model,
  run,
}: {
  readonly model: ModelEntry;
  readonly run: RunSummary;
}): ReactElement {
  return (
    <div className="flex flex-col gap-2.5">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <RunStatusDot status={run.status} />
        <TextLink
          render={
            <Link
              params={{ modelId: model.model_id, runId: run.id }}
              to="/models/$modelId/runs/$runId"
            />
          }
        >
          {run.code} {run.label}
        </TextLink>
        <span>
          <Num value={run.accepted_count} /> of <Num value={run.portfolio_count} />{" "}
          {plural(model.portfolio_noun, run.portfolio_count)}
        </span>
        <RelativeTime value={run.created_at} />
      </p>
      <dl className="grid grid-cols-3 gap-3">
        {run.kpis.slice(0, leading).map((kpi) => (
          <div className="min-w-0" key={kpi.key}>
            <dt className="truncate text-xs text-muted-foreground" title={kpi.label}>
              {kpi.label}
            </dt>
            <dd className="truncate font-display text-lg font-(--font-weight-heading)">
              <Figure format={kpi.format} headline value={kpi.value} />
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export { LatestRun };
