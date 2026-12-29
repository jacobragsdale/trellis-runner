/* The words and the tones of the API's enumerations, in one place. */

import type {
  ChangeType,
  Direction,
  GoodDirection,
  Mandate,
  PortfolioStatus,
  RuleStatus,
  RunStatus,
  SweepStatus,
} from "#api/client.ts";

/** A status's tone, as Badge, StatusDot and Alert all name it. */
type StatusTone = "destructive" | "info" | "neutral" | "success" | "warning";

const mandateLabels: Readonly<Record<Mandate, string>> = {
  institutional: "Institutional",
  insurance: "Insurance",
  muni_sma: "Muni SMA",
  taxable_sma: "Taxable SMA",
};

const mandates = ["muni_sma", "taxable_sma", "institutional", "insurance"] as const;

const directionLabels: Readonly<Record<Direction, string>> = {
  buy_only: "Buy only",
  mixed: "Mixed",
  sell_only: "Sell only",
};

const directions = ["buy_only", "mixed", "sell_only"] as const;

/** A run that turned every portfolio down decided something; one that failed did not. */
const runTones: Readonly<Record<RunStatus | "Cancelling" | "Cancelled", StatusTone>> = {
  Cancelling: "warning",
  Cancelled: "neutral",
  Completed: "success",
  Failed: "destructive",
  Partial: "warning",
  Queued: "neutral",
  Rejected: "warning",
  Running: "info",
};

const runStatuses = [
  "Completed",
  "Partial",
  "Rejected",
  "Failed",
  "Running",
  "Queued",
] as const satisfies readonly RunStatus[];

const sweepTones: Readonly<Record<SweepStatus, StatusTone>> = {
  Completed: "success",
  Failed: "destructive",
  Queued: "neutral",
  Running: "info",
};

const ruleTones: Readonly<Record<RuleStatus, StatusTone>> = {
  fail: "destructive",
  pass: "success",
  warn: "warning",
};

const ruleLabels: Readonly<Record<RuleStatus, string>> = {
  fail: "Fail",
  pass: "Pass",
  warn: "Warn",
};

const portfolioTones: Readonly<Record<PortfolioStatus, StatusTone>> = {
  accepted: "success",
  fault: "destructive",
  rejected: "warning",
};

const portfolioLabels: Readonly<Record<PortfolioStatus, string>> = {
  accepted: "Accepted",
  fault: "Fault",
  rejected: "Rejected",
};

const changeLabels: Readonly<Record<ChangeType, string>> = {
  added: "Added",
  modified: "Modified",
  removed: "Removed",
  unchanged: "Unchanged",
};

/** The tone of a change, by which way is good: none where the spec says neither is. */
function changeTone(change: number | null, good: GoodDirection): StatusTone {
  if (change === null || change === 0 || good === "neutral" || good === "target_zero") {
    return "neutral";
  }
  return change > 0 === (good === "up") ? "success" : "destructive";
}

/** A noun with a count's ending: `1 plan`, `12 plans`. */
function plural(noun: string, count: number): string {
  return count === 1 ? noun : `${noun}s`;
}

/** A label within a sentence: `Book yield` as `book yield`, and `C-1 charge` or `TEY` as they are. */
function inSentence(label: string): string {
  return /^[A-Z][a-z]/u.test(label) ? `${label.charAt(0).toLowerCase()}${label.slice(1)}` : label;
}

/** A run's code, for a run known only by its id: as the API writes it. */
function runCode(id: number): string {
  return `TS-${String(id).padStart(4, "0")}`;
}

export {
  changeLabels,
  changeTone,
  directionLabels,
  directions,
  inSentence,
  mandateLabels,
  mandates,
  plural,
  runCode,
  portfolioLabels,
  portfolioTones,
  ruleLabels,
  ruleTones,
  runStatuses,
  runTones,
  sweepTones,
};
export type { StatusTone };
