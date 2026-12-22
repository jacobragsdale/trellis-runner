/* The batch being set up, along the foot of the blotter: its tickets, what they come to, and the button that sends them.
 * It stays as the table is filtered and paged, so a batch may come from several. */

import { Button, Num } from "@basis/ui";
import type { ReactElement, ReactNode } from "react";

import type { BlotterSpec } from "#api/client.ts";
import { plural } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";

import { hasProblem, mostTickets, problemsOf, totalsOf } from "./tickets.ts";
import type { Draft } from "./tickets.ts";

interface BatchBarProps {
  readonly blotter: BlotterSpec;
  readonly drafts: readonly Draft[];
  readonly pending: boolean;
  readonly onSend: () => void;
  readonly onClear: () => void;
  /** The button that orders everything the filters match. */
  readonly everything: ReactNode;
}

function Figures({
  label,
  children,
}: {
  readonly label: string;
  readonly children: ReactNode;
}): ReactElement {
  return (
    <span className="flex flex-col">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="font-medium tabular-nums">{children}</span>
    </span>
  );
}

/** Why the batch cannot be sent, when it cannot. */
function heldBack(blotter: BlotterSpec, drafts: readonly Draft[]): string | undefined {
  if (drafts.length === 0) {
    return "Choose a proposal first.";
  }
  const wrong = drafts.filter((draft) => hasProblem(problemsOf(blotter, draft))).length;
  if (wrong > 0) {
    return `Put ${String(wrong)} ${plural("ticket", wrong)} right first.`;
  }
  return drafts.length > mostTickets
    ? `A batch takes ${String(mostTickets)} tickets at most.`
    : undefined;
}

function BatchBar(props: BatchBarProps): ReactElement {
  const { blotter, drafts, pending, onSend, onClear, everything } = props;
  const totals = totalsOf(drafts);
  const reason = heldBack(blotter, drafts);
  const net = valueText(totals.net, { decimals: 0, kind: "currency", signed: true });
  return (
    <section
      aria-label="The batch"
      className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-border bg-card px-4 py-2.5"
    >
      <Figures label="Tickets">
        <Num value={totals.count} />
      </Figures>
      <Figures label="Buy face">
        <Num decimals={0} value={totals.buy} />
      </Figures>
      <Figures label="Sell face">
        <Num decimals={0} value={totals.sell} />
      </Figures>
      <Figures label="Gross face">
        <Num decimals={0} value={totals.gross} />
      </Figures>
      <Figures label="Estimated net cash">
        {net}
        <span className="text-xs font-normal text-muted-foreground">
          {totals.net > 0 ? " raised" : totals.net < 0 ? " spent" : ""}
        </span>
      </Figures>
      <span className="ml-auto flex items-center gap-2">
        {drafts.length === 0 ? null : (
          <Button onClick={onClear} variant="ghost">
            Clear
          </Button>
        )}
        {everything}
        <Button
          disabled={reason !== undefined}
          disabledReason={reason}
          onClick={onSend}
          pending={pending}
        >
          {blotter.submit_label}
        </Button>
      </span>
    </section>
  );
}

export { BatchBar };
