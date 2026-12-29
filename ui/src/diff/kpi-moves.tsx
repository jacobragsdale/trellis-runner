/* Each headline number in both runs: where it stands now, what it was, and how far it moved. */

import type { ReactElement } from "react";

import type { KpiDiff } from "#api/client.ts";
import { HeadlineCard, HeadlineRow, Moved } from "#format/headline-card.tsx";
import { valueText } from "#format/value-text.ts";

/** How much of what it was the number moved by, which only an amount has: a percentage of a percentage misleads. */
function shareOf({ delta, delta_pct: share, format }: KpiDiff): string | undefined {
  return share === null || delta === 0 || format.kind === "percent" || format.kind === "bps"
    ? undefined
    : valueText(share, { decimals: 1, kind: "percent", signed: true });
}

function KpiMoves({ diffs }: { readonly diffs: readonly KpiDiff[] }): ReactElement {
  return (
    <HeadlineRow>
      {diffs.map((diff) => {
        const share = shareOf(diff);
        return (
          <HeadlineCard
            format={diff.format}
            key={diff.metric}
            label={diff.label}
            name={diff.metric}
            value={diff.compare}
          >
            {diff.delta === null ? (
              "Not in both runs"
            ) : (
              <>
                <span>from {valueText(diff.base, diff.format)}</span>
                <Moved
                  after={diff.compare}
                  before={diff.base}
                  format={diff.format}
                  good={diff.good}
                />
                {share === undefined ? null : <span>({share})</span>}
              </>
            )}
          </HeadlineCard>
        );
      })}
    </HeadlineRow>
  );
}

export { KpiMoves };
