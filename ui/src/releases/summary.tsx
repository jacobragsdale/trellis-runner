/* The top of a release check: the verdict, what stands in its way, what was compared and which two images. */

import {
  Alert,
  AlertDescription,
  AlertTitle,
  CircleCheckIcon,
  DateTime,
  MetricStrip,
  Num,
  OctagonXIcon,
  Spinner,
  TriangleAlertIcon,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { ReleaseCheck, ReleaseCounts, ReleaseVersion } from "#api/client.ts";

function Counts({ counts }: { readonly counts: ReleaseCounts }): ReactElement {
  const listed = counts.changed + counts.failed;
  return (
    <MetricStrip
      metrics={[
        { label: "Saved runs", value: <Num value={counts.saved_runs} /> },
        { label: "Results compared", value: <Num value={counts.results} /> },
        { label: "Match", value: <Num value={counts.matched} /> },
        { label: "Changed", value: <Num value={counts.changed} /> },
        { label: "Failed to solve", value: <Num value={counts.failed} /> },
        {
          label: "Reviewed",
          value: (
            <>
              <Num value={listed - counts.unreviewed} /> of <Num value={listed} />
            </>
          ),
        },
      ]}
    />
  );
}

function Versions({
  live,
  candidate,
}: {
  readonly live: ReleaseVersion;
  readonly candidate: ReleaseVersion;
}): ReactElement {
  return (
    <dl className="flex flex-col gap-1 text-sm">
      {[
        { name: "Live", ...live },
        { name: "Candidate", ...candidate },
      ].map(({ name, version, image }) => (
        <div className="flex flex-wrap items-baseline gap-x-4" key={name}>
          <dt className="w-20 text-muted-foreground">{name}</dt>
          <dd className="w-24 font-medium">{version}</dd>
          <dd className="min-w-0 font-mono text-xs break-all text-muted-foreground">{image}</dd>
        </div>
      ))}
    </dl>
  );
}

function Blockers({ check }: { readonly check: ReleaseCheck }): ReactElement {
  return (
    <ul className="flex list-disc flex-col gap-0.5 pl-4">
      {check.blockers.map((blocker) => (
        <li key={blocker}>{blocker}</li>
      ))}
      {check.message === "" ? null : <li>{check.message}</li>}
    </ul>
  );
}

function Verdict({ check }: { readonly check: ReleaseCheck }): ReactElement {
  const { sign_off: signed, verdict, candidate } = check;
  if (signed !== null) {
    return (
      <Alert variant="success">
        <CircleCheckIcon />
        <AlertTitle>
          {candidate.version} is signed off by {signed.signed_by}
        </AlertTitle>
        <AlertDescription>
          <DateTime value={signed.signed_at} />. {signed.note}
        </AlertDescription>
      </Alert>
    );
  }
  switch (verdict) {
    case "pending": {
      return (
        <Alert variant="info">
          <Spinner aria-hidden="true" />
          <AlertTitle>Solving the saved runs again on {candidate.version}</AlertTitle>
          <AlertDescription>The results show here when it finishes.</AlertDescription>
        </Alert>
      );
    }
    case "ready": {
      return (
        <Alert variant="success">
          <CircleCheckIcon />
          <AlertTitle>{candidate.version} is ready to sign off</AlertTitle>
          <AlertDescription>
            Every check passes and every difference is reviewed as expected.
          </AlertDescription>
        </Alert>
      );
    }
    case "needs_review": {
      return (
        <Alert variant="warning">
          <TriangleAlertIcon />
          <AlertTitle>{candidate.version} needs review</AlertTitle>
          <AlertDescription>
            <Blockers check={check} />
          </AlertDescription>
        </Alert>
      );
    }
    case "not_ready": {
      return (
        <Alert variant="destructive">
          <OctagonXIcon />
          <AlertTitle>{candidate.version} is not ready</AlertTitle>
          <AlertDescription>
            <Blockers check={check} />
          </AlertDescription>
        </Alert>
      );
    }
    default: {
      return verdict satisfies never;
    }
  }
}

export { Counts, Verdict, Versions };
