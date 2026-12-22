/* A sweep's variants side by side. How many portfolios each one accepted stands beside its numbers, since a mean over
 * fewer of them is not the same book. */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Num,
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

import type { SweepDetail, SweepPoint } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
import { runCode } from "#format/labels.ts";
import { missing, valueText } from "#format/value-text.ts";

import { sides } from "./frontier.ts";

interface PointsTableProps {
  readonly sweep: SweepDetail;
  /** The label of the point chosen in the chart. */
  readonly chosen: string | null;
  /** The variant being made a run of its own. */
  readonly promoting: number | undefined;
  readonly onPromote: (variantIndex: number) => void;
}

/** How many of the portfolios the variant accepted, and what stopped the others. */
function Accepted({ point }: { readonly point: SweepPoint }): ReactElement {
  const count = point.accepted_count + point.rejected_count + point.fault_count;
  return (
    <span className="flex flex-wrap gap-1">
      <Badge variant={point.accepted_count === count ? "success" : "warning"}>
        <span>
          <Num value={point.accepted_count} /> / <Num value={count} />
        </span>
      </Badge>
      {point.fault_count === 0 ? null : (
        <Badge variant="destructive">
          <span>
            <Num value={point.fault_count} /> faults
          </span>
        </Badge>
      )}
    </span>
  );
}

function PointsTable({ sweep, chosen, promoting, onPromote }: PointsTableProps): ReactElement {
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Every variant</CardTitle>
      </CardHeader>
      <CardContent>
        <Table striped>
          <TableHeader>
            <TableRow>
              <TableHead>{sweep.param_label ?? "Preset"}</TableHead>
              <TableHead>Accepted</TableHead>
              <TableHead>Frontier</TableHead>
              {sweep.table_metrics.map(({ metric, label }) => (
                <TableHead key={metric} variant="numeric">
                  {label}
                </TableHead>
              ))}
              <TableHead variant="numeric">Runtime</TableHead>
              <TableHead>A run of its own</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sweep.points.map((point) => (
              <TableRow
                data-point={point.variant_index}
                key={point.variant_index}
                selected={point.label === chosen}
              >
                <TableCell>
                  <span className="font-medium tabular-nums">{point.label}</span>
                </TableCell>
                <TableCell>
                  <Accepted point={point} />
                </TableCell>
                <TableCell>
                  {point.is_frontier ? (
                    <Badge variant="info">{sides.on}</Badge>
                  ) : (
                    <span className="text-muted-foreground">{missing}</span>
                  )}
                </TableCell>
                {sweep.table_metrics.map(({ metric, format }) => (
                  <TableCell key={metric} variant="numeric">
                    <Figure format={format} value={point.table_values[metric]} />
                  </TableCell>
                ))}
                <TableCell variant="numeric">
                  {valueText(point.seconds, { decimals: 2, kind: "number" })} s
                </TableCell>
                <TableCell>
                  <span className="flex items-center gap-2">
                    <Button
                      aria-label={`Promote to run: ${sweep.param_label ?? "Preset"} ${point.label}`}
                      disabled={promoting !== undefined}
                      onClick={() => {
                        onPromote(point.variant_index);
                      }}
                      pending={promoting === point.variant_index}
                      size="xs"
                      variant="outline"
                    >
                      Promote to run
                    </Button>
                    {point.promoted_run_id === null ? null : (
                      <TextLink
                        render={
                          <Link
                            params={{ modelId: sweep.model_id, runId: point.promoted_run_id }}
                            to="/models/$modelId/runs/$runId"
                          />
                        }
                      >
                        {runCode(point.promoted_run_id)}
                      </TextLink>
                    )}
                  </span>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export { PointsTable };
