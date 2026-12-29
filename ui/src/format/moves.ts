/* How far a number moved, and whether that is good: the same words and tones on a run's headline numbers, against what
 * they were before it, and on a comparison of two runs. */

import type { GoodDirection, ValueFormat } from "#api/client.ts";

import { changeTone } from "./labels.ts";
import type { StatusTone } from "./labels.ts";
import { valueText } from "./value-text.ts";

interface Move {
  readonly before: number | null;
  readonly after: number | null;
  /** Which way the spec says is good. */
  readonly good: GoodDirection;
}

const magnitude = (value: number): number => (value < 0 ? -value : value);

/** The tone of a move. A number that should be nothing is better nearer to it. */
function moveTone({ before, after, good }: Move): StatusTone {
  if (before === null || after === null) {
    return "neutral";
  }
  if (good === "target_zero") {
    const closer = magnitude(before) - magnitude(after);
    return closer === 0 ? "neutral" : closer > 0 ? "success" : "destructive";
  }
  return changeTone(after - before, good);
}

/** A change, with its sign. A percentage's is never a percentage, which would read as a share of what it was: a yield
 * moves by basis points, and a share of something by points, as its format says. */
function moveText(delta: number | null, format: ValueFormat): string {
  if (format.kind !== "percent") {
    return valueText(delta, format, true);
  }
  return format.change_in === "bps"
    ? valueText(delta, { decimals: 1, kind: "bps" }, true)
    : valueText(delta, format, true).replace("%", " pp");
}

/** What a screen reader says of a tone, which the eye reads from its colour. */
const moveWords: Readonly<Record<StatusTone, string>> = {
  destructive: ", worse",
  info: "",
  neutral: "",
  success: ", better",
  warning: "",
};

export { moveText, moveTone, moveWords };
export type { Move };
