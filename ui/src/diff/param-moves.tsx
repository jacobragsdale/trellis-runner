/* The params the two runs do not share. */

import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { ParamDiff, RunSummary, ViewSpec } from "#api/client.ts";
import { paramText } from "#format/value-text.ts";
import { fieldsOf } from "#launch/draft.ts";

interface ParamMovesProps {
  readonly spec: ViewSpec;
  readonly diffs: readonly ParamDiff[];
  readonly base: RunSummary;
  readonly compare: RunSummary;
}

function ParamMoves({ spec, diffs, base, compare }: ParamMovesProps): ReactElement {
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Params that differ</CardTitle>
      </CardHeader>
      <CardContent>
        {diffs.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            None: both runs had the same params, so what differs is their inputs.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Param</TableHead>
                <TableHead>{base.code}</TableHead>
                <TableHead>{compare.code}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {diffs.map((diff) => {
                const options = fieldsOf(spec).find(({ name }) => name === diff.name)?.options;
                const field = {
                  format: diff.format,
                  ...(options === undefined ? {} : { options }),
                };
                return (
                  <TableRow key={diff.name}>
                    <TableCell>{diff.label}</TableCell>
                    <TableCell>
                      <span className="text-muted-foreground">{paramText(field, diff.base)}</span>
                    </TableCell>
                    <TableCell>
                      <span className="font-medium">{paramText(field, diff.compare)}</span>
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

export { ParamMoves };
