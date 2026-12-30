/* Every release check the user started or was asked to review, and the form that starts another. */

import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Num,
  Page,
  QueryState,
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

import type { ReleaseCheckSummary } from "#api/client.ts";
import { useReleaseChecks } from "#releases/queries.ts";
import { StartCheck } from "#releases/start-check.tsx";
import { standingOf } from "#releases/words.ts";

function Checks({ items }: { readonly items: readonly ReleaseCheckSummary[] }): ReactElement {
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Checks</CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">None yet.</p>
        ) : (
          <Table striped>
            <TableHeader>
              <TableRow>
                <TableHead>Candidate</TableHead>
                <TableHead>Live</TableHead>
                <TableHead>Verdict</TableHead>
                <TableHead variant="numeric">Match</TableHead>
                <TableHead variant="numeric">Changed</TableHead>
                <TableHead variant="numeric">Failed</TableHead>
                <TableHead>Reviewer</TableHead>
                <TableHead>Started</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((check) => (
                <TableRow key={check.id}>
                  <TableCell>
                    <TextLink
                      render={<Link params={{ checkId: check.id }} to="/release-checks/$checkId" />}
                    >
                      {check.model_title} {check.candidate.version}
                    </TextLink>
                  </TableCell>
                  <TableCell>{check.live.version}</TableCell>
                  <TableCell>
                    <Badge dot variant={standingOf(check).tone}>
                      {standingOf(check).label}
                    </Badge>
                  </TableCell>
                  <TableCell variant="numeric">
                    <Num value={check.counts.matched} />
                  </TableCell>
                  <TableCell variant="numeric">
                    <Num value={check.counts.changed} />
                  </TableCell>
                  <TableCell variant="numeric">
                    <Num value={check.counts.failed} />
                  </TableCell>
                  <TableCell>{check.reviewer}</TableCell>
                  <TableCell>
                    <RelativeTime value={check.created_at} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

function ReleaseChecksPage(): ReactElement {
  const checks = useReleaseChecks();
  return (
    <Page
      description="Hold a candidate version against the live one, review what changed, and sign it off."
      title="Release checks"
    >
      <QueryState isEmpty={() => false} query={checks}>
        {({ items, startable }) => (
          <>
            <Checks items={items} />
            <StartCheck startable={startable} />
          </>
        )}
      </QueryState>
    </Page>
  );
}

export { ReleaseChecksPage };
