/* What became of each portfolio between the runs. Those only one of the runs had are called out first: the two books are
 * then not the same, and neither are their totals. */

import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  MetricStrip,
  Num,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TriangleAlertIcon,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { PortfolioStatus, PortfolioTransitions, RunSummary } from "#api/client.ts";
import { plural, portfolioLabels, portfolioTones } from "#format/labels.ts";
import { missing } from "#format/value-text.ts";

interface TransitionsProps {
  readonly transitions: PortfolioTransitions;
  readonly base: RunSummary;
  readonly compare: RunSummary;
  readonly noun: string;
}

function Mismatch({ transitions, base, compare, noun }: TransitionsProps): ReactElement | null {
  const { only_in_base: before, only_in_compare: after } = transitions;
  if (before === 0 && after === 0) {
    return null;
  }
  const parts = [
    ...(before === 0 ? [] : [`${String(before)} ${plural(noun, before)} only in ${base.code}`]),
    ...(after === 0 ? [] : [`${String(after)} only in ${compare.code}`]),
  ];
  return (
    <Alert variant="warning">
      <TriangleAlertIcon />
      <AlertTitle>These runs did not solve the same {plural(noun, 2)}</AlertTitle>
      <AlertDescription>
        {parts.join(", and ")}. A total here moves with who was in the run as well as with what was
        decided.
      </AlertDescription>
    </Alert>
  );
}

function Status({ status }: { readonly status: PortfolioStatus | null }): ReactElement {
  return status === null ? (
    <span className="text-muted-foreground">Not in the run</span>
  ) : (
    <Badge dot variant={portfolioTones[status]}>
      {portfolioLabels[status]}
    </Badge>
  );
}

function Transitions({ transitions, base, compare, noun }: TransitionsProps): ReactElement {
  const changed = transitions.changed_portfolios;
  const counts = [
    ["Accepted in both", transitions.stayed_accepted],
    ["Newly accepted", transitions.newly_accepted],
    ["Newly rejected", transitions.newly_rejected],
    ["Rejected in both", transitions.stayed_rejected],
  ] as const;
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>What became of each {noun}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-3">
          <MetricStrip
            metrics={counts.map(([label, count]) => ({
              key: label,
              label,
              value: <Num value={count} />,
            }))}
          />
          {changed.length === 0 ? (
            <p className="text-sm text-muted-foreground">No {noun} changed its outcome.</p>
          ) : (
            <details>
              <summary className="cursor-pointer text-sm font-medium">
                The {changed.length} that changed
              </summary>
              <div className="mt-2 max-h-80 overflow-auto rounded-md border border-border">
                <Table density="condensed" striped>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Portfolio</TableHead>
                      <TableHead>{base.code}</TableHead>
                      <TableHead>{compare.code}</TableHead>
                      <TableHead>Why</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {changed.map((change) => (
                      <TableRow key={change.portfolio_id}>
                        <TableCell>
                          <span className="font-medium">{change.portfolio_id}</span>
                        </TableCell>
                        <TableCell>
                          <Status status={change.base_status} />
                        </TableCell>
                        <TableCell>
                          <Status status={change.compare_status} />
                        </TableCell>
                        <TableCell variant="prose">
                          <span className="text-xs">{change.reason ?? missing}</span>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </details>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export { Mismatch, Transitions };
