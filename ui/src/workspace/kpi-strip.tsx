/* The run's headline numbers, each against what its spec holds it to. A limit takes its status's tone; what a number was
 * before is only a mark to read it against, and takes none. */

import {
  Badge,
  Button,
  InfoIcon,
  StatCard,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { KpiSpec, KpiValue } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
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
  const status = kpi.reference_status;
  const text = `${label} ${comparisons[comparison ?? "equal"]}${valueText(value, kpi.format)}`;
  return status === null ? (
    <Badge variant="neutral">{text}</Badge>
  ) : (
    <Badge dot variant={ruleTones[status]}>
      {text}
      <span className="sr-only">, {statusWords[status]}</span>
    </Badge>
  );
}

function Help({ kpi }: { readonly kpi: KpiValue }): ReactElement | null {
  return kpi.help === "" ? null : (
    <Tooltip>
      <TooltipTrigger
        render={<Button aria-label={`About ${kpi.label}`} size="icon-xs" variant="ghost" />}
      >
        <InfoIcon />
      </TooltipTrigger>
      <TooltipContent className="max-w-72">{kpi.help}</TooltipContent>
    </Tooltip>
  );
}

const strip = { "--kpi-columns": "repeat(auto-fit, minmax(11rem, 1fr))" };

function KpiStrip({ kpis }: { readonly kpis: readonly KpiValue[] }): ReactElement {
  return (
    <section
      aria-label="Headline numbers"
      className="grid grid-cols-(--kpi-columns) gap-3"
      style={strip}
    >
      {kpis.map((kpi) => (
        <StatCard
          footnote={
            <span className="flex min-h-6 items-center gap-1">
              <Reference kpi={kpi} />
              <Help kpi={kpi} />
            </span>
          }
          key={kpi.key}
          label={kpi.label}
          size="sm"
          value={<Figure format={kpi.format} value={kpi.value} />}
        />
      ))}
    </section>
  );
}

/** The same cards while the run is under way, so that nothing moves when it is solved. */
function PendingKpis({ kpis }: { readonly kpis: readonly KpiSpec[] }): ReactElement {
  return (
    <section
      aria-label="Headline numbers"
      className="grid grid-cols-(--kpi-columns) gap-3"
      style={strip}
    >
      {kpis.map((kpi) => (
        <StatCard key={kpi.key} label={kpi.label} loading size="sm" value="" />
      ))}
    </section>
  );
}

export { KpiStrip, PendingKpis };
