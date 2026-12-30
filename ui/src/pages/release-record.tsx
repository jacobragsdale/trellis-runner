/* A signed release check as it was signed, for paper or a PDF. */

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  DateTime,
  DescriptionList,
  Page,
  QueryState,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TextLink,
  apiPrefix,
} from "@basis/ui";
import { useParams } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useGetReleaseRecord } from "#api/client.ts";
import type { ReleaseRecord, SignedRun } from "#api/client.ts";
import { ChecklistTable, toleranceText } from "#releases/checklist.tsx";
import { DifferenceTable } from "#releases/differences.tsx";
import { useReleaseCheck } from "#releases/queries.ts";
import { Counts, Versions } from "#releases/summary.tsx";

function Runs({ runs }: { readonly runs: readonly SignedRun[] }): ReactElement {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Day</TableHead>
          <TableHead>Run</TableHead>
          <TableHead>Snapshot</TableHead>
          <TableHead variant="numeric">Portfolios</TableHead>
          <TableHead variant="numeric">Match</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {runs.map((run) => (
          <TableRow key={run.run_id}>
            <TableCell>{run.as_of_date}</TableCell>
            <TableCell>{run.run_id}</TableCell>
            <TableCell>
              <span className="font-mono text-xs">{run.snapshot_id}</span>
            </TableCell>
            <TableCell variant="numeric">{run.portfolio_count}</TableCell>
            <TableCell variant="numeric">{run.matched_count}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Signed({
  record,
  digest,
}: {
  readonly record: ReleaseRecord;
  readonly digest: string | undefined;
}): ReactElement {
  return (
    <div className="flex flex-col gap-4">
      <DescriptionList
        items={[
          { term: "Signed by", description: record.signed_by },
          { term: "Signed at", description: <DateTime value={record.signed_at} /> },
          { term: "Started by", description: record.started_by },
          { term: "Note", description: record.note },
          {
            term: "Record digest",
            description: <span className="font-mono text-xs break-all">sha256:{digest}</span>,
          },
        ]}
      />
      <Versions candidate={record.candidate} live={record.live} />
      <Counts counts={record.counts} />
      <Card size="sm">
        <CardHeader variant="band">
          <CardTitle>Checklist</CardTitle>
        </CardHeader>
        <CardContent>
          <ChecklistTable checks={record.checks} />
          <p className="mt-2 text-xs text-muted-foreground">{toleranceText(record.tolerance)}</p>
        </CardContent>
      </Card>
      <Card size="sm">
        <CardHeader variant="band">
          <CardTitle>Differences</CardTitle>
        </CardHeader>
        <CardContent>
          <DifferenceTable items={record.differences} />
        </CardContent>
      </Card>
      <Card size="sm">
        <CardHeader variant="band">
          <CardTitle>Saved runs compared</CardTitle>
        </CardHeader>
        <CardContent>
          <Runs runs={record.saved_runs} />
        </CardContent>
      </Card>
    </div>
  );
}

function ReleaseRecordPage(): ReactElement {
  const { checkId } = useParams({ from: "/release-checks/$checkId/record" });
  const record = useGetReleaseRecord(checkId);
  const check = useReleaseCheck(checkId);
  const held = record.data?.data;
  return (
    <Page
      actions={
        <>
          <TextLink download href={`${apiPrefix}/release-checks/${String(checkId)}/record`}>
            Download JSON
          </TextLink>
          <Button
            onClick={() => {
              window.print();
            }}
            variant="outline"
          >
            Print
          </Button>
        </>
      }
      description="As it was signed. It records a decision, and deployed nothing."
      title={
        held === undefined
          ? "Signed record"
          : `${held.model_title} ${held.candidate.version} signed off`
      }
    >
      <QueryState query={record}>
        {(found) => <Signed digest={check.data?.data.sign_off?.sha256} record={found} />}
      </QueryState>
    </Page>
  );
}

export { ReleaseRecordPage };
