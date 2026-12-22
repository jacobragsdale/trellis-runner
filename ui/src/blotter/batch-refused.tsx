/* Why a batch was refused, ticket by ticket. The API records all of a batch or none, so what the user set up is still as
 * it was, to put right and send again. */

import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
  Button,
  ErrorAlert,
  OctagonXIcon,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { Ticket } from "#api/client.ts";
import { plural } from "#format/labels.ts";

import { refusalsOf } from "./tickets.ts";

/** How many problems the alert lists before it counts the rest. */
const listed = 5;

interface BatchRefusedProps {
  readonly error: unknown;
  readonly tickets: readonly Ticket[];
  readonly onDismiss: () => void;
}

function BatchRefused({ error, tickets, onDismiss }: BatchRefusedProps): ReactElement | null {
  if (error === null || error === undefined) {
    return null;
  }
  const refusals = refusalsOf(error, tickets);
  if (refusals.length === 0) {
    return <ErrorAlert action={{ label: "Dismiss", onClick: onDismiss }} error={error} />;
  }
  return (
    <Alert variant="destructive">
      <OctagonXIcon />
      <AlertTitle>
        Nothing was ordered: the batch was refused whole, and all of it was rolled back
      </AlertTitle>
      <AlertDescription>
        <ul className="flex flex-col gap-0.5">
          {refusals.slice(0, listed).map(({ ticket, field, detail }) => (
            <li key={`${ticket?.proposal_id ?? ""} ${field ?? ""} ${detail}`}>
              {ticket === undefined ? null : (
                <span className="font-medium">
                  {ticket.portfolio_id}, {ticket.proposal_id}
                  {field === undefined || field === "proposal_id"
                    ? ""
                    : `, ${field === "face_usd" ? "size" : field === "limit_price" ? "limit" : field}`}
                  :{" "}
                </span>
              )}
              {detail}
            </li>
          ))}
          {refusals.length > listed ? (
            <li>
              and {refusals.length - listed} more {plural("problem", refusals.length - listed)}
            </li>
          ) : null}
        </ul>
      </AlertDescription>
      <AlertAction>
        <Button onClick={onDismiss} size="sm" variant="outline">
          Dismiss
        </Button>
      </AlertAction>
    </Alert>
  );
}

export { BatchRefused };
