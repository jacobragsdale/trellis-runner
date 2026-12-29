/* How close a rule came to its limit: the portfolio nearest it, or furthest past it, and its numbers. It reads one row
 * of the run's checks, which the engine finds among however many there are. */

import { Skeleton } from "@basis/ui";
import { useView } from "@basis/ui/analytics";
import type { Dataset, FrameData } from "@basis/ui/analytics";
import type { ReactElement } from "react";

import type { CompliancePanelSpec, RuleSummary } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
import { missing } from "#format/value-text.ts";
import { unitFormat } from "#spec/units.ts";

/** The standard column of a check that says how far inside its limit it was, in the rule's own unit. */
const headroom = "headroom";

/** The number in a frame's first row, if it holds one. */
function numberIn(frame: FrameData, column: string): number | null {
  const cell = frame.columns.find(({ name }) => name === column)?.value(0);
  return cell?.kind === "number" ? cell.value : null;
}

function textIn(frame: FrameData, column: string): string {
  return frame.columns.find(({ name }) => name === column)?.text(0) ?? "";
}

interface ClosestCheckProps {
  readonly panel: CompliancePanelSpec;
  readonly dataset: Dataset;
  readonly rule: RuleSummary;
}

function ClosestCheck({ panel, dataset, rule }: ClosestCheckProps): ReactElement {
  const actual = panel.actual_column ?? "actual";
  const limit = panel.limit_column ?? "limit";
  const { frame } = useView(
    dataset,
    {
      columns: ["portfolio_id", actual, limit],
      filters: [{ column: "rule_id", columns: [], op: "eq", value: rule.rule_id, values: [] }],
      sort: [{ column: headroom }],
    },
    { viewport: { columnCount: 3, firstColumn: 0, firstRow: 0, rowCount: 1 } },
  );
  if (frame === null) {
    return <Skeleton className="h-4 w-40" />;
  }
  if (frame.rowCount === 0) {
    return <span className="text-muted-foreground">{missing}</span>;
  }
  const { value: format } = unitFormat(rule.unit);
  return (
    <span className="flex items-baseline gap-1.5">
      <span className="font-medium">
        <Figure format={format} value={numberIn(frame, actual)} />
      </span>
      <span className="text-xs text-muted-foreground">against</span>
      <Figure format={format} value={numberIn(frame, limit)} />
      <span className="text-xs text-muted-foreground">{textIn(frame, "portfolio_id")}</span>
    </span>
  );
}

export { ClosestCheck, headroom };
