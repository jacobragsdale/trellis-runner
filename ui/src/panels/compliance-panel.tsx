/* The run's rules: each at its worst, with how many portfolios passed it, came close and failed. A rule chosen opens
 * every portfolio's own check of it, the closest to its limit first. The counts come from the run itself, so they hold
 * for a thousand accounts without reading one of their checks. */

import {
  Button,
  Badge,
  Num,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@basis/ui";
import { Grid } from "@basis/ui/analytics";
import type { Dataset, LayoutInput } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import type { CompliancePanelSpec, RuleSummary } from "#api/client.ts";
import { plural, ruleLabels, ruleTones } from "#format/labels.ts";
import { unitFormat } from "#spec/units.ts";

import { ClosestCheck, headroom } from "./closest-check.tsx";
import { filtersFor } from "./cross-filter.ts";
import { PanelCard } from "./panel-card.tsx";
import { useRunDataset } from "./run-dataset.ts";
import type { PanelProps } from "./types.ts";

const severity = { fail: 0, pass: 2, warn: 1 } as const;

/** The rules, the worst first, and otherwise in the model's own order. */
function worstFirst(rules: readonly RuleSummary[]): readonly RuleSummary[] {
  return rules.toSorted((one, other) => {
    const severityDelta = severity[one.worst_status] - severity[other.worst_status];
    if (severityDelta !== 0) return severityDelta;
    if (one.fail_count !== other.fail_count) return other.fail_count - one.fail_count;
    return other.warn_count - one.warn_count;
  });
}

/** Every portfolio's check of one rule. */
function checksLayout(panel: CompliancePanelSpec, rule: RuleSummary): LayoutInput {
  const { layout: format } = unitFormat(rule.unit);
  const status = panel.status_column ?? "status";
  const actual = panel.actual_column ?? "actual";
  const limit = panel.limit_column ?? "limit";
  return {
    cells: {
      [status]: {
        kind: "badge",
        values: { fail: "negative", pass: "positive", warn: "warning" },
      },
    },
    columns: ["portfolio_id", status, actual, limit, headroom, panel.detail_column ?? "detail"],
    filters: [{ column: "rule_id", columns: [], op: "eq", value: rule.rule_id, values: [] }],
    formats: { [actual]: format, [headroom]: format, [limit]: format },
    sort: [{ column: headroom }],
    titles: {
      [actual]: "Actual",
      [headroom]: "Headroom",
      [limit]: "Limit",
      [panel.detail_column ?? "detail"]: "What it checks",
      [status]: "Status",
      portfolio_id: "Portfolio",
    },
  };
}

interface RulesProps {
  readonly panel: CompliancePanelSpec;
  readonly dataset: Dataset;
  readonly rules: readonly RuleSummary[];
  readonly chosen: string | undefined;
  readonly onChoose: (rule: string | undefined) => void;
}

function Count({
  value,
  tone,
}: {
  readonly value: number;
  readonly tone: "destructive" | "success" | "warning";
}): ReactElement {
  return value === 0 ? (
    <span className="text-muted-foreground">0</span>
  ) : (
    <Badge variant={tone}>
      <Num value={value} />
    </Badge>
  );
}

function RuleTable({ panel, dataset, rules, chosen, onChoose }: RulesProps): ReactElement {
  return (
    <Table density="condensed">
      <TableHeader>
        <TableRow>
          <TableHead>Rule</TableHead>
          <TableHead>Category</TableHead>
          <TableHead>Worst</TableHead>
          <TableHead variant="numeric">Pass</TableHead>
          <TableHead variant="numeric">Warn</TableHead>
          <TableHead variant="numeric">Fail</TableHead>
          <TableHead>Closest to its limit</TableHead>
          <TableHead>What it checks</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rules.map((rule) => (
          <TableRow
            key={rule.rule_id}
            onSelect={() => {
              onChoose(rule.rule_id === chosen ? undefined : rule.rule_id);
            }}
            selected={rule.rule_id === chosen}
          >
            <TableCell>
              <span className="font-medium">{rule.rule}</span>
            </TableCell>
            <TableCell>
              <span className="text-muted-foreground">{rule.category}</span>
            </TableCell>
            <TableCell>
              <Badge dot variant={ruleTones[rule.worst_status]}>
                {ruleLabels[rule.worst_status]}
              </Badge>
            </TableCell>
            <TableCell variant="numeric">
              <Num value={rule.pass_count} />
            </TableCell>
            <TableCell variant="numeric">
              <Count tone="warning" value={rule.warn_count} />
            </TableCell>
            <TableCell variant="numeric">
              <Count tone="destructive" value={rule.fail_count} />
            </TableCell>
            <TableCell>
              <ClosestCheck dataset={dataset} panel={panel} rule={rule} />
            </TableCell>
            <TableCell className="max-w-md" variant="prose">
              <span className="text-xs text-muted-foreground">{rule.detail}</span>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function RuleCards({ panel, dataset, rules, chosen, onChoose }: RulesProps): ReactElement {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {rules.map((rule) => (
        <li key={rule.rule_id}>
          <Button
            variant="outline"
            aria-pressed={rule.rule_id === chosen}
            className="h-auto w-full"
            onClick={() => {
              onChoose(rule.rule_id === chosen ? undefined : rule.rule_id);
            }}
            type="button"
          >
            <span className="flex w-full flex-col items-start gap-1.5 py-1 text-left whitespace-normal">
              <span className="flex w-full items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-medium">{rule.rule}</span>
                <Badge dot variant={ruleTones[rule.worst_status]}>
                  {ruleLabels[rule.worst_status]}
                </Badge>
              </span>
              <ClosestCheck dataset={dataset} panel={panel} rule={rule} />
              <span className="text-xs text-muted-foreground tabular-nums">
                <Num value={rule.pass_count} /> pass · <Num value={rule.warn_count} /> warn ·{" "}
                <Num value={rule.fail_count} /> fail
              </span>
              <span className="text-xs text-muted-foreground">{rule.detail}</span>
            </span>
          </Button>
        </li>
      ))}
    </ul>
  );
}

function CompliancePanel(props: PanelProps<CompliancePanelSpec>): ReactElement {
  const { spec, run, panel, filters } = props;
  const dataset = useRunDataset(run.id, panel.dataset);
  const [chosen, setChosen] = useState<string>();
  const rules = worstFirst(run.compliance_summary);
  const rule = rules.find(({ rule_id: id }) => id === chosen);
  const shown = { chosen, dataset, onChoose: setChosen, panel, rules };
  const noun = spec.portfolio_noun ?? "portfolio";
  return (
    <PanelCard grows panel={panel}>
      <div className="flex flex-col gap-4">
        {panel.display === "cards" ? <RuleCards {...shown} /> : <RuleTable {...shown} />}
        {rule === undefined ? (
          <p className="text-xs text-muted-foreground">
            Choose a rule to see each {noun}&apos;s own check of it.
          </p>
        ) : (
          <section aria-label={`Checks of ${rule.rule}`} className="flex flex-col gap-2">
            <h2 className="text-sm font-semibold">
              {rule.rule}, across{" "}
              <Num value={rule.pass_count + rule.warn_count + rule.fail_count} />{" "}
              {plural(noun, rule.pass_count + rule.warn_count + rule.fail_count)}
            </h2>
            <div className="h-80">
              <Grid
                asOf={run.as_of_date}
                dataset={dataset}
                externalFilters={[...filtersFor(spec, panel, filters)]}
                key={rule.rule_id}
                label={`Checks of ${rule.rule}`}
                defaultLayout={checksLayout(panel, rule)}
                rowKey="portfolio_id"
                toolbar={{ group: false, totals: false }}
              />
            </div>
          </section>
        )}
      </div>
    </PanelCard>
  );
}

export { CompliancePanel };
