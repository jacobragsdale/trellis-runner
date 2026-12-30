/* The words and the tones of a release check. */

import type {
  DifferenceDecision,
  ReleaseCheckStatus,
  ReleaseCheckSummary,
  ReleaseVerdict,
} from "#api/client.ts";
import type { StatusTone } from "#format/labels.ts";

interface Word {
  readonly label: string;
  readonly tone: StatusTone;
}

const verdictWords: Readonly<Record<ReleaseVerdict, Word>> = {
  needs_review: { label: "Needs review", tone: "warning" },
  not_ready: { label: "Not ready", tone: "destructive" },
  pending: { label: "Running", tone: "info" },
  ready: { label: "Ready", tone: "success" },
};

const checkWords: Readonly<Record<ReleaseCheckStatus, Word>> = {
  fail: { label: "Fails", tone: "destructive" },
  pass: { label: "Passes", tone: "success" },
  person: { label: "Needs a person", tone: "warning" },
};

const decisionWords: Readonly<Record<DifferenceDecision, Word>> = {
  expected: { label: "Expected", tone: "success" },
  problem: { label: "Problem", tone: "destructive" },
};

/** Where the check stands, in a word: a signed one says so. */
function standingOf({
  sign_off: signed,
  verdict,
}: Pick<ReleaseCheckSummary, "sign_off" | "verdict">): Word {
  return signed === null ? verdictWords[verdict] : { label: "Signed off", tone: "success" };
}

export { checkWords, decisionWords, standingOf };
