/* A run's status, as a badge or as a dot in a list. */

import { Badge, Spinner, StatusDot } from "@basis/ui";
import type { ReactElement } from "react";

import type { RunStatus, SweepStatus } from "#api/client.ts";
import { runTones, sweepTones } from "#format/labels.ts";

import { isActive } from "./active.ts";

function RunStatusBadge({ status }: { readonly status: RunStatus }): ReactElement {
  return (
    <Badge dot={!isActive(status)} variant={runTones[status]}>
      {isActive(status) ? <Spinner aria-hidden="true" /> : null}
      {status}
    </Badge>
  );
}

function RunStatusDot({ status }: { readonly status: RunStatus }): ReactElement {
  return <StatusDot variant={runTones[status]}>{status}</StatusDot>;
}

function SweepStatusBadge({ status }: { readonly status: SweepStatus }): ReactElement {
  return (
    <Badge dot={!isActive(status)} variant={sweepTones[status]}>
      {isActive(status) ? <Spinner aria-hidden="true" /> : null}
      {status}
    </Badge>
  );
}

export { RunStatusBadge, RunStatusDot, SweepStatusBadge };
