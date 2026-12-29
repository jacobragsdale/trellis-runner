/* The ticket rules read the model's guardrails as the worker does (worker/src/trellis_worker/results/orders.py). */

import { ApiError } from "@basis/ui";
import { describe, expect, test } from "vite-plus/test";

import type { BlotterSpec, Proposal } from "#api/client.ts";

import { cashOf, draftOf, problemsOf, refusalsOf, ticketsOf, totalsOf } from "./tickets.ts";

const blotter: BlotterSpec = {
  allowed_sides: ["Buy", "Sell"],
  compliance_badges: [],
  extra_columns: [],
  guardrail_notes: [],
  lot_increment_usd: 5000,
  min_trade_usd: 25_000,
  price_tolerance_pts: 0.25,
  submit_label: "Send",
};

const proposal: Proposal = {
  active_order_id: null,
  bond_id: "C-15",
  compliance: {},
  cost_usd: 10,
  extra: {},
  face_usd: 100_000,
  issuer_name: "Contoso",
  limit_price: 97.2412,
  net_money_usd: 98_000,
  order_status: null,
  ordered_face_usd: null,
  portfolio_id: "PENSION",
  proposal_id: "PENSION:C-15:S",
  side: "Sell",
};

const draft = draftOf(proposal);

describe("problemsOf", () => {
  test("takes the proposal as it is, and a limit at either edge of the tolerance", () => {
    expect(problemsOf(blotter, draft)).toEqual({});
    expect(problemsOf(blotter, { ...draft, limit: 97.4912 })).toEqual({});
    expect(problemsOf(blotter, { ...draft, limit: 96.9912 })).toEqual({});
  });

  test.each([
    [105_000, "No more than the $100,000 proposed."],
    [20_000, "At least $25,000."],
    [30_001, "In multiples of $5,000."],
    [null, "Give a size."],
    ["1..5", "This is not an amount."],
  ])("refuses a size of %s", (face, message) => {
    expect(problemsOf(blotter, { ...draft, face })).toEqual({ face_usd: message });
  });

  test.each([
    [97.4913, "From 96.9912 to 97.4912."],
    [97.24125, "No finer than 0.0001."],
    [null, "Give a limit."],
  ])("refuses a limit of %s", (limit, message) => {
    expect(problemsOf(blotter, { ...draft, limit })).toEqual({ limit_price: message });
  });

  test("lets a proposal smaller than the smallest trade go whole", () => {
    const small = draftOf({ ...proposal, face_usd: 10_000 });
    expect(problemsOf(blotter, small)).toEqual({});
    expect(problemsOf(blotter, { ...small, face: 5000 })).toEqual({
      face_usd: "At least $10,000.",
    });
  });
});

describe("the batch's money", () => {
  test("a sale raises cash, moved by how far its limit is from the proposal's", () => {
    expect(cashOf(draft)).toBe(98_000);
    expect(cashOf({ ...draft, face: 50_000, limit: 97.3412 })).toBe(49_050);
  });

  test("a purchase pays it, and the net has the sign of what is left", () => {
    const buy = draftOf({ ...proposal, face_usd: 40_000, net_money_usd: 39_000, side: "Buy" });
    expect(totalsOf([draft, buy])).toEqual({
      buy: 40_000,
      count: 2,
      gross: 140_000,
      net: 59_000,
      sell: 100_000,
    });
  });
});

test("every ticket says its side, and a refusal's pointer finds the ticket it is about", () => {
  const tickets = ticketsOf([draft, draftOf({ ...proposal, proposal_id: "PENSION:T-06:S" })]);
  expect(tickets.map(({ side }) => side)).toEqual(["Sell", "Sell"]);
  const refused = new ApiError(
    422,
    {
      detail: "None of the 2 tickets was ordered.",
      errors: [{ detail: "Order in multiples of $5,000.", pointer: "#/tickets/1/face_usd" }],
      status: 422,
      title: "Unprocessable",
      type: "about:blank",
    },
    "None of the 2 tickets was ordered.",
  );
  expect(refusalsOf(refused, tickets)).toEqual([
    { detail: "Order in multiples of $5,000.", field: "face_usd", ticket: tickets[1] },
  ]);
  expect(refusalsOf(new Error("lost"), tickets)).toEqual([]);
});
