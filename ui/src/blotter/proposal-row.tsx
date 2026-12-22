/* One proposal in the blotter. Choosing it, by its box or by either number, opens its size and its limit to change. */

import {
  AmountInput,
  Badge,
  Checkbox,
  Money,
  Num,
  StatusDot,
  TableCell,
  TableRow,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { Proposal, ViewSpec } from "#api/client.ts";
import { CellValue } from "#format/cell-value.tsx";
import { ruleLabels, ruleTones } from "#format/labels.ts";
import { missing } from "#format/value-text.ts";
import { datasetOf } from "#spec/layouts.ts";

import { draftOf, priceDecimals, problemsOf } from "./tickets.ts";
import type { Draft, Entry } from "./tickets.ts";

interface ProposalRowProps {
  readonly spec: ViewSpec;
  readonly proposal: Proposal;
  /** The ticket being set up for it, once it is chosen. */
  readonly draft: Draft | undefined;
  readonly onDraft: (proposal: Proposal, draft: Draft | undefined) => void;
}

/** How the proposal's portfolio stands on each rule its orders are badged with. */
function Compliance({
  spec,
  proposal,
}: {
  readonly spec: ViewSpec;
  readonly proposal: Proposal;
}): ReactElement {
  return (
    <span className="flex gap-2">
      {spec.blotter.compliance_badges.map(({ rule_id: id, label }) => {
        const status = proposal.compliance[id];
        return status === undefined || status === null ? null : (
          <StatusDot
            aria-label={`${label}: ${ruleLabels[status]}`}
            key={id}
            title={`${label}: ${ruleLabels[status]}`}
            variant={ruleTones[status]}
          />
        );
      })}
    </span>
  );
}

interface EntryCellProps {
  readonly name: string;
  readonly draft: Draft | undefined;
  readonly value: Entry | undefined;
  readonly problem: string | undefined;
  /** The number the model proposed, as the row reads it until it is chosen. */
  readonly proposed: ReactElement;
  readonly disabled: boolean;
  readonly onOpen: () => void;
  readonly onChange: (value: Entry) => void;
}

/** A number of the proposal that becomes a field once the proposal is chosen. */
function EntryCell(props: EntryCellProps): ReactElement {
  const { name, draft, value, problem, proposed, disabled, onOpen, onChange } = props;
  if (disabled) {
    return <TableCell variant="numeric">{proposed}</TableCell>;
  }
  return (
    <TableCell variant="numeric">
      {draft === undefined ? (
        <button
          className="cursor-text rounded-sm underline decoration-border decoration-dotted underline-offset-4 outline-none hover:decoration-foreground focus-visible:bg-muted"
          onClick={onOpen}
          type="button"
        >
          <span className="sr-only">{name}, </span>
          {proposed}
        </button>
      ) : (
        <span className="ml-auto flex w-36 flex-col">
          <AmountInput
            aria-label={name}
            errors={problem === undefined ? undefined : [{ message: problem }]}
            onValueChange={onChange}
            size="sm"
            value={value}
          />
        </span>
      )}
    </TableCell>
  );
}

function ProposalRow({ spec, proposal, draft, onDraft }: ProposalRowProps): ReactElement {
  const ordered = proposal.active_order_id !== null;
  const problems = draft === undefined ? {} : problemsOf(spec.blotter, draft);
  const columns = datasetOf(spec, spec.blotter.dataset ?? "proposals")?.columns ?? [];
  const open = (): void => {
    onDraft(proposal, draftOf(proposal));
  };
  const change = (changes: Partial<Pick<Draft, "face" | "limit">>): void => {
    if (draft !== undefined) {
      onDraft(proposal, { ...draft, ...changes });
    }
  };
  return (
    <TableRow data-proposal={proposal.proposal_id} selected={draft !== undefined}>
      <TableCell>
        <Checkbox
          aria-label={`Order ${proposal.proposal_id}`}
          checked={draft !== undefined}
          disabled={ordered}
          onCheckedChange={(checked) => {
            onDraft(proposal, checked ? draftOf(proposal) : undefined);
          }}
        />
      </TableCell>
      <TableCell>
        <span className="font-medium">{proposal.portfolio_id}</span>
      </TableCell>
      <TableCell>
        <span className="flex flex-col">
          <span className="font-medium">{proposal.bond_id}</span>
          <span className="text-xs text-muted-foreground">{proposal.issuer_name ?? missing}</span>
        </span>
      </TableCell>
      <TableCell>
        <Badge variant={proposal.side === "Buy" ? "info" : "neutral"}>{proposal.side}</Badge>
      </TableCell>
      <EntryCell
        disabled={ordered}
        draft={draft}
        name={`Size of ${proposal.proposal_id}`}
        onChange={(value) => {
          change({ face: value });
        }}
        onOpen={open}
        problem={problems.face_usd}
        proposed={<Num decimals={0} value={proposal.face_usd} />}
        value={draft?.face}
      />
      <EntryCell
        disabled={ordered}
        draft={draft}
        name={`Limit of ${proposal.proposal_id}`}
        onChange={(value) => {
          change({ limit: value });
        }}
        onOpen={open}
        problem={problems.limit_price}
        proposed={<Num decimals={priceDecimals} value={proposal.limit_price} />}
        value={draft?.limit}
      />
      <TableCell variant="numeric">
        <Money decimals={0} value={proposal.net_money_usd} />
      </TableCell>
      <TableCell variant="numeric">
        <Money decimals={0} value={proposal.cost_usd} />
      </TableCell>
      {spec.blotter.extra_columns.map(({ column, good }) => {
        const value = proposal.extra[column];
        const cell = (
          <CellValue
            column={columns.find(({ name }) => name === column)}
            good={good}
            value={value}
          />
        );
        return typeof value === "number" ? (
          <TableCell key={column} variant="numeric">
            {cell}
          </TableCell>
        ) : (
          <TableCell key={column}>{cell}</TableCell>
        );
      })}
      <TableCell>
        <Compliance proposal={proposal} spec={spec} />
      </TableCell>
      <TableCell>
        {ordered ? (
          <Badge dot variant="success">
            Order {proposal.active_order_id}:{" "}
            <Num abbreviate="M" decimals={2} value={proposal.ordered_face_usd} />
          </Badge>
        ) : proposal.order_status === "Cancelled" ? (
          <Badge variant="neutral">Cancelled</Badge>
        ) : (
          <span className="text-muted-foreground">{missing}</span>
        )}
      </TableCell>
    </TableRow>
  );
}

export { ProposalRow };
