/* One portfolio's result from both versions, side by side. */

import {
  Badge,
  SectionHeader,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@basis/ui";
import type { ReactElement } from "react";

import type {
  DifferenceDetail as Detail,
  MetricPair,
  PortfolioEnding,
  RowChange,
  TableChange,
  ValueFormat,
  ViewSpec,
} from "#api/client.ts";
import { CellValue } from "#format/cell-value.tsx";
import { Figure } from "#format/figure.tsx";
import { portfolioLabels, portfolioTones } from "#format/labels.ts";
import { moveText } from "#format/moves.ts";
import { missing } from "#format/value-text.ts";

const rowWords = {
  added: { label: "Added", tone: "info" },
  changed: { label: "Changed", tone: "neutral" },
  removed: { label: "Removed", tone: "warning" },
} as const;

/** Amounts below this are read to more places. */
const large = 1000;

/** The most places a figure is written to. */
const finest = 6;

/** How a metric reads: as the spec says, and to as many places as it takes to see that it moved. */
function formatOf({ format, before, after }: MetricPair): ValueFormat {
  const size = Math.max(Math.abs(before ?? 0), Math.abs(after ?? 0));
  const held: ValueFormat = format ?? {
    decimals: size >= large || [before, after].every((each) => Number.isInteger(each ?? 0)) ? 0 : 4,
    kind: "number",
  };
  if (before === null || after === null || before === after) {
    return held;
  }
  let decimals = held.decimals ?? 2;
  while (decimals < finest && !/[1-9]/u.test(moveText(after - before, { ...held, decimals }))) {
    decimals += 1;
  }
  return { ...held, decimals };
}

function Ending({
  name,
  ending,
}: {
  readonly name: string;
  readonly ending: PortfolioEnding;
}): ReactElement {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-lg border border-border px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">{name}</span>
        {ending.status === null ? (
          <Badge variant="neutral">No result</Badge>
        ) : (
          <Badge dot variant={portfolioTones[ending.status]}>
            {portfolioLabels[ending.status]}
          </Badge>
        )}
      </div>
      {ending.reasons.length === 0 ? (
        <p className="text-xs text-muted-foreground">No reasons against it</p>
      ) : (
        ending.reasons.map((reason) => (
          <p className="text-sm" key={reason}>
            {reason}
          </p>
        ))
      )}
    </div>
  );
}

function Metrics({ metrics }: { readonly metrics: readonly MetricPair[] }): ReactElement {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Metric</TableHead>
          <TableHead variant="numeric">Live</TableHead>
          <TableHead variant="numeric">Candidate</TableHead>
          <TableHead variant="numeric">Change</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {metrics.map((metric) => {
          const format = formatOf(metric);
          const { before, after } = metric;
          return (
            <TableRow key={metric.name}>
              <TableCell>{metric.label}</TableCell>
              <TableCell variant="numeric">
                <Figure format={format} value={before} />
              </TableCell>
              <TableCell variant="numeric">
                <Figure format={format} value={after} />
              </TableCell>
              <TableCell variant="numeric">
                {before === null || after === null ? missing : moveText(after - before, format)}
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

function Rows({
  spec,
  table,
}: {
  readonly spec: ViewSpec;
  readonly table: TableChange;
}): ReactElement {
  const columns = spec.datasets.find(({ name }) => name === table.table)?.columns ?? [];
  const cells = ({ change, key, cells: changed }: RowChange): readonly ReactElement[] =>
    changed.map(({ column: name, before, after }, place) => {
      const column = columns.find((each) => each.name === name);
      return (
        <TableRow key={`${key} ${name}`}>
          <TableCell>
            {place === 0 ? (
              <span className="flex items-center gap-2">
                <span className="font-medium">{key}</span>
                {change === "changed" ? null : (
                  <Badge variant={rowWords[change].tone}>{rowWords[change].label}</Badge>
                )}
              </span>
            ) : (
              <span className="sr-only">{key}</span>
            )}
          </TableCell>
          <TableCell>{column?.label ?? name}</TableCell>
          <TableCell variant="numeric">
            <CellValue column={column} value={before} />
          </TableCell>
          <TableCell variant="numeric">
            <CellValue column={column} value={after} />
          </TableCell>
        </TableRow>
      );
    });
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Row</TableHead>
          <TableHead>Column</TableHead>
          <TableHead variant="numeric">Live</TableHead>
          <TableHead variant="numeric">Candidate</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>{table.rows.flatMap(cells)}</TableBody>
    </Table>
  );
}

function DifferenceDetail({
  spec,
  detail,
}: {
  readonly spec: ViewSpec;
  readonly detail: Detail;
}): ReactElement {
  const changed = detail.metrics.filter((metric) => metric.changed);
  const same = detail.metrics.length - changed.length;
  return (
    <div className="flex flex-col gap-5">
      <div className="grid gap-3 sm:grid-cols-2">
        <Ending ending={detail.before} name="Live" />
        <Ending ending={detail.after} name="Candidate" />
      </div>
      <section className="flex flex-col gap-2">
        <SectionHeader
          description={same === 0 ? undefined : `${String(same)} more are the same.`}
          level="h3"
          title="Metrics that changed"
        />
        {changed.length === 0 ? (
          <p className="text-sm text-muted-foreground">None.</p>
        ) : (
          <Metrics metrics={changed} />
        )}
      </section>
      {detail.tables.map((table) => (
        <details
          className="rounded-lg border border-border"
          key={table.table}
          open={table === detail.tables[0]}
        >
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
            {spec.datasets.find(({ name }) => name === table.table)?.title ?? table.table}:{" "}
            {table.row_count} rows differ
            {table.rows.length < table.row_count
              ? `, first ${String(table.rows.length)} shown`
              : ""}
          </summary>
          <div className="overflow-x-auto border-t border-border px-3 py-2">
            <Rows spec={spec} table={table} />
          </div>
        </details>
      ))}
    </div>
  );
}

export { DifferenceDetail };
