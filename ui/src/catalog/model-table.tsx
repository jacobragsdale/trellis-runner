import { runnerMode } from "#runner.ts";
/* The catalogue as a table, for a reader who knows the models and wants their latest runs side by side. */

import {
  ButtonLink,
  Card,
  CardContent,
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

import type { ModelEntry } from "#api/client.ts";
import { directionLabels, mandateLabels } from "#format/labels.ts";
import { missing, valueText } from "#format/value-text.ts";
import { RunStatusDot } from "#runs/run-status.tsx";

/** What the row's own link does not open. */
function RowActions({ modelId }: { readonly modelId: string }): ReactElement {
  return (
    <span className="flex justify-end gap-1">
      <ButtonLink
        render={<Link params={{ modelId }} search={{ launch: "new" }} to="/models/$modelId" />}
        size="xs"
        variant="ghost"
      >
        New run
      </ButtonLink>
      {runnerMode ? null : (
        <ButtonLink
          render={<Link params={{ modelId }} to="/models/$modelId/diff" />}
          size="xs"
          variant="ghost"
        >
          Compare
        </ButtonLink>
      )}
    </span>
  );
}

function ModelTable({ models }: { readonly models: readonly ModelEntry[] }): ReactElement {
  return (
    <Card size="sm">
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Model</TableHead>
              <TableHead>Mandate</TableHead>
              <TableHead>Direction</TableHead>
              <TableHead>Latest run</TableHead>
              <TableHead>Its lead number</TableHead>
              <TableHead variant="numeric">Runs</TableHead>
              <TableHead>
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {models.map((model) => {
              const run = model.latest_run;
              const [lead] = run?.kpis ?? [];
              return (
                <TableRow data-model={model.model_id} key={model.model_id}>
                  <TableCell>
                    <TextLink
                      render={<Link params={{ modelId: model.model_id }} to="/models/$modelId" />}
                    >
                      {model.short_title}
                    </TextLink>
                  </TableCell>
                  <TableCell>{mandateLabels[model.mandate]}</TableCell>
                  <TableCell>{directionLabels[model.direction]}</TableCell>
                  <TableCell>
                    {run === null ? (
                      missing
                    ) : (
                      <span className="flex items-center gap-2">
                        <RunStatusDot status={run.status} />
                        <span className="text-xs text-muted-foreground">
                          {run.code} <RelativeTime value={run.created_at} />
                        </span>
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    {lead === undefined ? (
                      missing
                    ) : (
                      <span className="tabular-nums">
                        {valueText(lead.value, lead.format)}{" "}
                        <span className="text-xs text-muted-foreground">{lead.label}</span>
                      </span>
                    )}
                  </TableCell>
                  <TableCell variant="numeric">
                    <Num value={model.run_count} />
                  </TableCell>
                  <TableCell>
                    <RowActions modelId={model.model_id} />
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export { ModelTable };
