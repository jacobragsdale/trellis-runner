/* Each headline number in both runs: where it stands now, what it was, and how far it moved. */

import { Badge, StatCard } from "@basis/ui";
import type { ReactElement } from "react";

import type { KpiDiff } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
import { valueText } from "#format/value-text.ts";

import { moveText, moveTone } from "./changes.ts";

function Move({ diff }: { readonly diff: KpiDiff }): ReactElement {
  const share =
    diff.delta_pct === null || diff.delta === 0
      ? ""
      : ` (${valueText(diff.delta_pct, { decimals: 1, kind: "percent", signed: true })})`;
  return diff.delta === null ? (
    <span>Not in both runs</span>
  ) : (
    <Badge variant={moveTone(diff)}>
      {diff.delta === 0 ? "No change" : `${moveText(diff)}${share}`}
    </Badge>
  );
}

function KpiMoves({ diffs }: { readonly diffs: readonly KpiDiff[] }): ReactElement {
  return (
    <section
      aria-label="Headline numbers"
      className="grid grid-cols-(--kpi-columns) gap-3"
      style={{ "--kpi-columns": "repeat(auto-fit, minmax(12rem, 1fr))" }}
    >
      {diffs.map((diff) => (
        <StatCard
          data-metric={diff.metric}
          footnote={
            <span className="flex flex-wrap items-center gap-2">
              <Move diff={diff} />
              <span>from {valueText(diff.base, diff.format)}</span>
            </span>
          }
          key={diff.metric}
          label={diff.label}
          size="sm"
          value={<Figure format={diff.format} value={diff.compare} />}
        />
      ))}
    </section>
  );
}

export { KpiMoves };
