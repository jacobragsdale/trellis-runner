/* What a run's reader must know before its numbers: that the model's code failed on a portfolio, which is a fault to
 * fix, and that its rules turned some down, which is a decision. The two are never added together. */

import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
  Badge,
  Button,
  Num,
  OctagonXIcon,
  RefreshCwIcon,
  RelativeTime,
  Spinner,
  TriangleAlertIcon,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { PortfolioStatus, RejectionReason, RunDetail } from "#api/client.ts";
import { plural } from "#format/labels.ts";
import { isActive } from "#runs/active.ts";

/** How many reasons an alert gives before the inspector gives the rest. */
const shownReasons = 3;

function Reasons({ reasons }: { readonly reasons: readonly RejectionReason[] }): ReactElement {
  return (
    <ul className="mt-1 flex flex-col gap-1">
      {reasons.slice(0, shownReasons).map((reason) => (
        <li className="flex items-baseline gap-2" key={reason.reason}>
          <Badge variant={reason.is_fault ? "destructive" : "warning"}>
            <Num value={reason.count} />
          </Badge>
          <span className="min-w-0 text-sm" title={reason.example}>
            {reason.reason}
            <span className="text-muted-foreground">
              {": "}
              {reason.portfolio_ids.slice(0, shownReasons).join(", ")}
              {reason.count > shownReasons ? "…" : ""}
            </span>
          </span>
        </li>
      ))}
      {reasons.length > shownReasons ? (
        <li className="text-xs text-muted-foreground">
          and {reasons.length - shownReasons} other{" "}
          {plural("reason", reasons.length - shownReasons)}
        </li>
      ) : null}
    </ul>
  );
}

interface RunAlertsProps {
  readonly run: RunDetail;
  /** What the desk calls one of the model's portfolios. */
  readonly noun: string;
  readonly onInspect: (status: PortfolioStatus) => void;
  /** Opens the launch sheet on this run's own params: on its own inputs, or on today's where it has none saved. */
  readonly onTweak: () => void;
}

/** The way on from a run that did not turn out: its params, open to change, over the inputs it had. */
function Tweak({ onTweak }: Pick<RunAlertsProps, "onTweak">): ReactElement {
  return (
    <Button onClick={onTweak} size="sm">
      <RefreshCwIcon data-icon="inline-start" />
      Tweak params &amp; replay
    </Button>
  );
}

function RunAlerts({ run, noun, onInspect, onTweak }: RunAlertsProps): ReactElement {
  const faults = run.top_rejection_reasons.filter((reason) => reason.is_fault);
  const refusals = run.top_rejection_reasons.filter((reason) => !reason.is_fault);
  return (
    <>
      {run.status === "Failed" ? (
        <Alert variant="destructive">
          <OctagonXIcon />
          <AlertTitle>{run.code} failed</AlertTitle>
          <AlertDescription>
            {run.message === ""
              ? "It accepted no portfolio, and at least one met a fault."
              : run.message}
          </AlertDescription>
          {run.fault_count > 0 ? null : (
            <AlertAction>
              <Tweak onTweak={onTweak} />
            </AlertAction>
          )}
        </Alert>
      ) : null}
      {run.fault_count > 0 ? (
        <Alert variant="destructive">
          <OctagonXIcon />
          <AlertTitle>
            The model&apos;s code failed on <Num value={run.fault_count} />{" "}
            {plural(noun, run.fault_count)}. This is a fault to fix, not a decision.
          </AlertTitle>
          <AlertDescription>
            <Reasons reasons={faults} />
          </AlertDescription>
          <AlertAction>
            <Button
              onClick={() => {
                onInspect("fault");
              }}
              size="sm"
              variant="outline"
            >
              Inspect the faults
            </Button>
          </AlertAction>
        </Alert>
      ) : null}
      {run.rejected_count > 0 ? (
        <Alert variant="warning">
          <TriangleAlertIcon />
          <AlertTitle>
            The rules turned down <Num value={run.rejected_count} /> of{" "}
            <Num value={run.portfolio_count} /> {plural(noun, run.portfolio_count)}
          </AlertTitle>
          <AlertDescription>
            <Reasons reasons={refusals} />
          </AlertDescription>
          <AlertAction>
            <span className="flex flex-wrap items-center gap-2">
              <Button
                onClick={() => {
                  onInspect("rejected");
                }}
                size="sm"
                variant="outline"
              >
                Inspect the rejected
              </Button>
              <Tweak onTweak={onTweak} />
            </span>
          </AlertAction>
        </Alert>
      ) : null}
    </>
  );
}

/** What stands over a run that is still being solved. */
function RunProgress({
  run,
  noun,
}: {
  readonly run: RunDetail;
  readonly noun: string;
}): ReactElement | null {
  if (!isActive(run.status)) {
    return null;
  }
  return (
    <Alert variant="info">
      <AlertTitle>
        <span className="flex items-center gap-2">
          <Spinner aria-hidden="true" />
          <span>
            {run.status === "Queued" ? (
              <>{run.code} is waiting its turn. The runner will start it when a Job slot opens.</>
            ) : (
              <>
                Solving <Num value={run.portfolio_count} /> {plural(noun, run.portfolio_count)}
              </>
            )}
          </span>
        </span>
      </AlertTitle>
      <AlertDescription>
        <span className="text-xs">
          {run.label}, asked for <RelativeTime value={run.created_at} />. This page fills in by
          itself.
        </span>
      </AlertDescription>
    </Alert>
  );
}

export { RunAlerts, RunProgress };
