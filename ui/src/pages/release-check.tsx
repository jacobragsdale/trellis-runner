/* One release check, from the answer at the top to the signature at the foot. */

import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  ButtonLink,
  Page,
  QueryState,
  TriangleAlertIcon,
} from "@basis/ui";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { ReleaseCheck } from "#api/client.ts";
import { Checklist } from "#releases/checklist.tsx";
import { Differences } from "#releases/differences.tsx";
import type { Opened } from "#releases/differences.tsx";
import { useReleaseCheck } from "#releases/queries.ts";
import { SignOff } from "#releases/sign-off.tsx";
import { Counts, Verdict, Versions } from "#releases/summary.tsx";
import { TryIt } from "#releases/try-it.tsx";
import { standingOf } from "#releases/words.ts";

function FailedDays({ check }: { readonly check: ReleaseCheck }): ReactElement | null {
  const failed = check.saved_runs.filter(({ error }) => error !== null);
  return failed.length === 0 ? null : (
    <Alert variant="destructive">
      <TriangleAlertIcon />
      <AlertTitle>The candidate stopped on some days</AlertTitle>
      <AlertDescription>
        {failed.map((day) => (
          <p key={day.run_id}>
            {day.as_of_date}: {day.error}
          </p>
        ))}
      </AlertDescription>
    </Alert>
  );
}

function Results({ check }: { readonly check: ReleaseCheck }): ReactElement {
  const { portfolio, run } = useSearch({ from: "/release-checks/$checkId/" });
  const navigate = useNavigate({ from: "/release-checks/$checkId" });
  const opened: Opened | undefined =
    portfolio === undefined || run === undefined ? undefined : { portfolio, run };
  return (
    <>
      <FailedDays check={check} />
      <Checklist check={check} />
      <Differences
        check={check}
        onOpen={(next) => {
          void navigate({
            replace: true,
            resetScroll: false,
            search: next === undefined ? {} : { portfolio: next.portfolio, run: next.run },
          });
        }}
        opened={opened}
      />
      <TryIt check={check} />
      <SignOff check={check} />
      <p className="text-xs text-muted-foreground">
        Replays use the inputs each run saved. They test the model, and not the live data feeds that
        supply it.
      </p>
    </>
  );
}

function ReleaseCheckPage(): ReactElement {
  const { checkId } = useParams({ from: "/release-checks/$checkId/" });
  const query = useReleaseCheck(checkId);
  const check = query.data?.data;
  return (
    <Page
      actions={
        check === undefined || check.sign_off === null ? undefined : (
          <ButtonLink
            render={<Link params={{ checkId }} to="/release-checks/$checkId/record" />}
            variant="outline"
          >
            Signed record
          </ButtonLink>
        )
      }
      description={
        check === undefined
          ? undefined
          : `Version ${check.candidate.version} against live ${check.live.version}. Started by ${check.started_by}, reviewed by ${check.reviewer}.`
      }
      meta={
        check === undefined ? undefined : (
          <Badge dot variant={standingOf(check).tone}>
            {standingOf(check).label}
          </Badge>
        )
      }
      title={
        check === undefined ? "Release check" : `${check.model_title} ${check.candidate.version}`
      }
    >
      <QueryState query={query}>
        {(held) => (
          <div className="flex flex-col gap-4">
            <Verdict check={held} />
            {held.checks.length === 0 ? null : <Counts counts={held.counts} />}
            <Versions candidate={held.candidate} live={held.live} />
            {held.checks.length === 0 ? null : <Results check={held} />}
          </div>
        )}
      </QueryState>
    </Page>
  );
}

export { ReleaseCheckPage };
