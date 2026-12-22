/* One proposal in the blotter. Choosing it, by its box or by either number, opens its size and its limit to change. The
 * row keeps its height and its columns their widths, chosen or not: what is wrong with a ticket takes the place of its
 * money, which means nothing until it is put right. */

import {
  Badge,
  Checkbox,
  Money,
  Num,
  StatusDot,
  TableCell,
  TableRow,
  amountSuffixes,
} from "@basis/ui";
import { useId } from "react";
import type { ReactElement } from "react";

import type { Proposal, ViewSpec } from "#api/client.ts";
import { AmountField } from "#format/amount-field.tsx";
import type { Entry } from "#format/amount-field.tsx";
import { CellValue } from "#format/cell-value.tsx";
import { ruleLabels, ruleTones } from "#format/labels.ts";
import { entryText, missing } from "#format/value-text.ts";
import { datasetOf } from "#spec/layouts.ts";

import { draftOf, priceDecimals, problemsOf } from "./tickets.ts";
import type { Draft } from "./tickets.ts";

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
  readonly decimals: number;
  readonly invalid: boolean;
  /** The element that says what is wrong with it. */
  readonly problemId: string;
  /** The number the model proposed, as the row reads it until it is chosen. */
  readonly proposed: ReactElement;
  readonly disabled: boolean;
  readonly onOpen: () => void;
  readonly onChange: (value: Entry) => void;
}

/** A number of the proposal that becomes a field once the proposal is chosen. */
function EntryCell(props: EntryCellProps): ReactElement {
  const { name, draft, value = null, decimals, invalid, problemId } = props;
  const { proposed, disabled, onOpen, onChange } = props;
  if (disabled) {
    return <TableCell variant="numeric">{proposed}</TableCell>;
  }
  return (
    <TableCell className="w-38 min-w-38" variant="numeric">
      {draft === undefined ? (
        <button
          className="cursor-text rounded-sm underline decoration-input decoration-dotted underline-offset-4 outline-none hover:decoration-foreground focus-visible:outline-solid focus-visible:outline focus-visible:outline-offset-(--focus-offset) focus-visible:outline-ring"
          onClick={onOpen}
          type="button"
        >
          <span className="sr-only">{name}, </span>
          {proposed}
        </button>
      ) : (
        <AmountField
          aria-describedby={invalid ? problemId : undefined}
          aria-label={name}
          className="ml-auto w-36"
          invalid={invalid}
          onValueChange={onChange}
          suffixes={amountSuffixes}
          value={value}
          written={(amount) => entryText(amount, { decimals, kind: "number" })}
        />
      )}
    </TableCell>
  );
}

function ProposalRow({ spec, proposal, draft, onDraft }: ProposalRowProps): ReactElement {
  const ordered = proposal.active_order_id !== null;
  const problems = draft === undefined ? {} : problemsOf(spec.blotter, draft);
  const problemId = useId();
  const wrong = [problems.face_usd, problems.limit_price].filter((found) => found !== undefined);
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
        decimals={0}
        disabled={ordered}
        draft={draft}
        invalid={problems.face_usd !== undefined}
        name={`Size of ${proposal.proposal_id}`}
        onChange={(value) => {
          change({ face: value });
        }}
        onOpen={open}
        problemId={problemId}
        proposed={<Num decimals={0} value={proposal.face_usd} />}
        value={draft?.face}
      />
      <EntryCell
        decimals={priceDecimals}
        disabled={ordered}
        draft={draft}
        invalid={problems.limit_price !== undefined}
        name={`Limit of ${proposal.proposal_id}`}
        onChange={(value) => {
          change({ limit: value });
        }}
        onOpen={open}
        problemId={problemId}
        proposed={<Num decimals={priceDecimals} value={proposal.limit_price} />}
        value={draft?.limit}
      />
      {wrong.length === 0 ? (
        <>
          <TableCell variant="numeric">
            <Money decimals={0} value={proposal.net_money_usd} />
          </TableCell>
          <TableCell variant="numeric">
            <Money decimals={0} value={proposal.cost_usd} />
          </TableCell>
        </>
      ) : (
        <TableCell colSpan={2}>
          {/* No width of its own, so that the words fit the two columns rather than stretch them. */}
          <span
            className="line-clamp-2 w-0 min-w-full text-xs leading-tight font-medium whitespace-normal text-destructive"
            id={problemId}
            role="alert"
            title={wrong.join(" ")}
          >
            {wrong.join(" ")}
          </span>
        </TableCell>
      )}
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
