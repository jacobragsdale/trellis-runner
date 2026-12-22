/* The run's headline numbers, each against what its spec reads it by. A limit is a badge in the tone of whether it holds,
 * with its sign: `Cap ≤ 40.0%`. What a number was before the run is no limit, so it is plain text with how far the
 * number has moved from it: `Before 33.6 bp`, `-12.4 bp`. */

import { Badge } from "@basis/ui";
import type { ReactElement } from "react";

import type { KpiSpec, KpiValue } from "#api/client.ts";
import { HeadlineCard, HeadlineRow, Moved } from "#format/headline-card.tsx";
import { ruleTones } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";

/** How a limit is written before its number. */
const comparisons = { at_least: "≥ ", at_most: "≤ ", equal: "" } as const;

const statusWords = { fail: "outside", pass: "within", warn: "off" } as const;

function Reference({ kpi }: { readonly kpi: KpiValue }): ReactElement | null {
  const { reference_label: label, reference_value: value, reference_comparison: comparison } = kpi;
  if (label === null || value === null) {
    return null;
  }
  if (comparison === "was") {
    return (
      <>
        <span>
          {label} {valueText(value, kpi.format)}
        </span>
        <Moved after={kpi.value} before={value} format={kpi.format} good={kpi.good} />
      </>
    );
  }
  const status = kpi.reference_status;
  const text = `${label} ${comparisons[comparison ?? "equal"]}${valueText(value, kpi.format)}`;
  return status === null ? (
    <Badge variant="outline">{text}</Badge>
  ) : (
    <Badge dot variant={ruleTones[status]}>
      {text}
      <span className="sr-only">, {statusWords[status]}</span>
    </Badge>
  );
}

function KpiStrip({ kpis }: { readonly kpis: readonly KpiValue[] }): ReactElement {
  return (
    <HeadlineRow>
      {kpis.map((kpi) => (
        <HeadlineCard
          format={kpi.format}
          help={kpi.help}
          key={kpi.key}
          label={kpi.label}
          name={kpi.key}
          value={kpi.value}
        >
          <Reference kpi={kpi} />
        </HeadlineCard>
      ))}
    </HeadlineRow>
  );
}

/** The same cards while the run is under way, so that nothing moves when it is solved. */
function PendingKpis({ kpis }: { readonly kpis: readonly KpiSpec[] }): ReactElement {
  return (
    <HeadlineRow>
      {kpis.map((kpi) => (
        <HeadlineCard
          format={kpi.format}
          key={kpi.key}
          label={kpi.label}
          loading
          name={kpi.key}
          value={null}
        />
      ))}
    </HeadlineRow>
  );
}

export { KpiStrip, PendingKpis };
