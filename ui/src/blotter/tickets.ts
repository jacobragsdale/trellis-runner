/* Orders as a user sets them up: a proposal, and the size and the limit they give it. The API holds every ticket to the
 * model's guardrails and takes a batch whole or not at all; the same rules are read here, from the same spec, so that a
 * mistake shows as it is typed. */

import { isApiError, numberText } from "@basis/ui";
import { roundToTick, sumPrecise } from "@basis/ui/numbers";
import { z } from "zod";

import type { BlotterSpec, Proposal, Ticket } from "#api/client.ts";

/** The finest price an order may name: a ten-thousandth of a point. */
const priceTick = 0.0001;
const priceDecimals = 4;
const pointsInPar = 100;
const cent = 0.01;

/** The most tickets one batch takes. */
const mostTickets = 1000;

/** What a field holds: a number, nothing, or text that is no number yet. */
type Entry = number | string | null;

interface Draft {
  readonly proposal: Proposal;
  readonly face: Entry;
  readonly limit: Entry;
}

type TicketField = "face_usd" | "limit_price";

/** The problem with each field of a ticket that has one. */
type TicketProblems = Partial<Readonly<Record<TicketField, string>>>;

/** A proposal's key among its run's: its own id is unique only within its portfolio. */
function keyOf({
  portfolio_id: portfolio,
  proposal_id: proposal,
}: Pick<Proposal, "portfolio_id" | "proposal_id">): string {
  return `${portfolio} ${proposal}`;
}

/** The proposal as the model wrote it, ready to order. */
function draftOf(proposal: Proposal): Draft {
  return { face: proposal.face_usd, limit: proposal.limit_price, proposal };
}

function priceText(price: number): string {
  return numberText(price, { decimals: priceDecimals });
}

function faceProblem(blotter: BlotterSpec, { face, proposal }: Draft): string | undefined {
  if (typeof face !== "number") {
    return face === null ? "Give a size." : "This is not an amount.";
  }
  const least =
    proposal.face_usd < blotter.min_trade_usd ? proposal.face_usd : blotter.min_trade_usd;
  if (face > proposal.face_usd) {
    return `No more than the $${numberText(proposal.face_usd)} proposed.`;
  }
  if (face < least) {
    return `At least $${numberText(least)}.`;
  }
  return face % blotter.lot_increment_usd === 0
    ? undefined
    : `In multiples of $${numberText(blotter.lot_increment_usd)}.`;
}

function limitProblem(blotter: BlotterSpec, { limit, proposal }: Draft): string | undefined {
  if (typeof limit !== "number") {
    return limit === null ? "Give a limit." : "This is not a price.";
  }
  const low = roundToTick(proposal.limit_price - blotter.price_tolerance_pts, priceTick);
  const high = roundToTick(proposal.limit_price + blotter.price_tolerance_pts, priceTick);
  if (limit < low || limit > high) {
    return `From ${priceText(low)} to ${priceText(high)}.`;
  }
  return roundToTick(limit, priceTick) === limit
    ? undefined
    : `No finer than ${priceText(priceTick)}.`;
}

/** What the guardrails say is wrong with a ticket: nothing, when it may be sent. */
function problemsOf(blotter: BlotterSpec, draft: Draft): TicketProblems {
  const face = faceProblem(blotter, draft);
  const limit = limitProblem(blotter, draft);
  return {
    ...(face === undefined ? {} : { face_usd: face }),
    ...(limit === undefined ? {} : { limit_price: limit }),
  };
}

function hasProblem(problems: TicketProblems): boolean {
  return problems.face_usd !== undefined || problems.limit_price !== undefined;
}

/** The cash a ticket raises, or pays, which is negative, as the API works it out: its share of the proposal's money,
 * moved by how far its limit is from the proposal's. */
function cashOf({ proposal, face, limit }: Draft): number {
  if (typeof face !== "number" || typeof limit !== "number" || proposal.face_usd === 0) {
    return 0;
  }
  const share = (proposal.net_money_usd * face) / proposal.face_usd;
  const moved = (face * (limit - proposal.limit_price)) / pointsInPar;
  const money = roundToTick(share + moved, cent);
  return proposal.side === "Sell" ? money : -money;
}

interface BatchTotals {
  readonly count: number;
  readonly buy: number;
  readonly sell: number;
  readonly gross: number;
  /** Positive when the batch raises cash. */
  readonly net: number;
}

function totalsOf(drafts: readonly Draft[]): BatchTotals {
  const faces = (side: Proposal["side"]): number =>
    sumPrecise(
      drafts.flatMap(({ proposal, face }) =>
        proposal.side === side && typeof face === "number" ? [face] : [],
      ),
    );
  const buy = faces("Buy");
  const sell = faces("Sell");
  return {
    buy,
    count: drafts.length,
    gross: buy + sell,
    net: sumPrecise(drafts.map((draft) => cashOf(draft))),
    sell,
  };
}

/** The tickets as the API takes them, each with its side said, so that a proposal that changed hands is refused. Only
 * drafts without a problem become tickets. */
function ticketsOf(drafts: readonly Draft[]): Ticket[] {
  return drafts.flatMap(({ proposal, face, limit }) =>
    typeof face === "number" && typeof limit === "number"
      ? [
          {
            face_usd: face,
            limit_price: limit,
            portfolio_id: proposal.portfolio_id,
            proposal_id: proposal.proposal_id,
            side: proposal.side,
          },
        ]
      : [],
  );
}

/** One thing the API found wrong with a batch, and the ticket it is about, when it names one. */
interface Refusal {
  readonly ticket: Ticket | undefined;
  readonly field: string | undefined;
  readonly detail: string;
}

/** The problem document's list of what is wrong, and where. */
const refusedFields = z.array(z.object({ detail: z.string(), pointer: z.string().nullish() }));

/** Every problem a refused batch had, each found by the pointer the API gives it, such as `#/tickets/3/face_usd`. */
function refusalsOf(error: unknown, tickets: readonly Ticket[]): readonly Refusal[] {
  const found = refusedFields.safeParse(isApiError(error) ? error.problem.errors : undefined);
  return (found.data ?? []).map(({ detail, pointer }) => {
    const [, place, field] = /^#\/tickets\/(\d+)\/(\w+)$/u.exec(pointer ?? "") ?? [];
    return {
      detail,
      field,
      ticket: place === undefined ? undefined : tickets[Number(place)],
    };
  });
}

export {
  cashOf,
  draftOf,
  hasProblem,
  keyOf,
  mostTickets,
  priceDecimals,
  problemsOf,
  refusalsOf,
  ticketsOf,
  totalsOf,
};
export type { BatchTotals, Draft, Entry, Refusal, TicketField, TicketProblems };
