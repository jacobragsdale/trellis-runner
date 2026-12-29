/* The model's order rules, before any order: what it may trade, in what size, how near the proposal's price, and how
 * its run stands on the rules its orders are badged with. */

import { Alert, AlertDescription, AlertTitle, Badge, InfoIcon, Num } from "@basis/ui";
import type { ReactElement } from "react";

import type { BlotterSpec, RunDetail } from "#api/client.ts";
import { ruleTones } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";

function dollars(value: number): string {
  return valueText(value, { decimals: 0, kind: "currency" });
}

function RuleStrip({
  blotter,
  run,
}: {
  readonly blotter: BlotterSpec;
  readonly run: RunDetail;
}): ReactElement {
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {blotter.compliance_badges.map((badge) => {
        const rule = run.compliance_summary.find(({ rule_id: id }) => id === badge.rule_id);
        const failed = rule?.fail_count ?? 0;
        const warned = rule?.warn_count ?? 0;
        return (
          <Badge
            dot
            key={badge.rule_id}
            title={rule?.rule}
            variant={rule === undefined ? "neutral" : ruleTones[rule.worst_status]}
          >
            {badge.label}
            {failed > 0 ? (
              <span>
                : <Num value={failed} /> outside
              </span>
            ) : warned > 0 ? (
              <span>
                : <Num value={warned} /> off
              </span>
            ) : null}
          </Badge>
        );
      })}
    </span>
  );
}

function Guardrails({
  blotter,
  run,
}: {
  readonly blotter: BlotterSpec;
  readonly run: RunDetail;
}): ReactElement {
  return (
    <Alert variant="info">
      <InfoIcon />
      <AlertTitle>
        <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span>
            {blotter.allowed_sides.length > 1
              ? "Buys and sells"
              : `${blotter.allowed_sides.join()}s only`}
          </span>
          <span>Lots of {dollars(blotter.lot_increment_usd)}</span>
          <span>At least {dollars(blotter.min_trade_usd)}</span>
          <span>
            Limits within <Num decimals={2} value={blotter.price_tolerance_pts} /> points of the
            proposal
          </span>
          <RuleStrip blotter={blotter} run={run} />
        </span>
      </AlertTitle>
      <AlertDescription>
        <ul className="list-disc pl-4">
          {blotter.guardrail_notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}

export { Guardrails };
