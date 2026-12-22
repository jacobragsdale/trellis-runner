/* A model's sweeps, newest first. */

import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Num,
  RelativeTime,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TextLink,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { RunSummary, SweepSummary } from "#api/client.ts";
import { SweepStatusBadge } from "#runs/run-status.tsx";

/** What a sweep varies. */
function variedBy({ param_label: label, param_name: name }: SweepSummary): string {
  return label ?? name ?? "Presets";
}

function PastSweeps({
  sweeps,
  runs,
}: {
  readonly sweeps: readonly SweepSummary[];
  readonly runs: readonly RunSummary[];
}): ReactElement {
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Past sweeps</CardTitle>
      </CardHeader>
      <CardContent>
        {sweeps.length === 0 ? (
          <p className="text-sm text-muted-foreground">None yet.</p>
        ) : (
          <Table striped>
            <TableHeader>
              <TableRow>
                <TableHead>Sweep</TableHead>
                <TableHead>Varies</TableHead>
                <TableHead>From</TableHead>
                <TableHead variant="numeric">Variants</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Started</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sweeps.map((sweep) => {
                const base = runs.find(({ id }) => id === sweep.base_run_id);
                return (
                  <TableRow key={sweep.id}>
                    <TableCell>
                      <TextLink
                        render={
                          <Link
                            params={{ modelId: sweep.model_id, sweepId: sweep.id }}
                            to="/models/$modelId/sweeps/$sweepId"
                          />
                        }
                      >
                        Sweep {sweep.id}
                      </TextLink>
                    </TableCell>
                    <TableCell>{variedBy(sweep)}</TableCell>
                    <TableCell>
                      {base === undefined
                        ? `Run ${String(sweep.base_run_id)}`
                        : `${base.code}, ${base.label}`}
                    </TableCell>
                    <TableCell variant="numeric">
                      <Num value={sweep.variant_count} />
                    </TableCell>
                    <TableCell>
                      <SweepStatusBadge status={sweep.status} />
                    </TableCell>
                    <TableCell>
                      <RelativeTime value={sweep.created_at} />
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

export { PastSweeps };
