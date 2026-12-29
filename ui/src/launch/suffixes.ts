/* How a param's number is typed: a rate with its unit, `4.6%` or `460bp`, and anything else plainly, or as `250k`. */

import { amountSuffixes, rateSuffixes } from "@basis/ui";

import type { ParamFieldSpec } from "#api/client.ts";

function isRate({ format }: Pick<ParamFieldSpec, "format">): boolean {
  return format?.kind === "percent" || format?.kind === "bps";
}

function suffixesOf(field: Pick<ParamFieldSpec, "format">): Readonly<Record<string, number>> {
  return isRate(field) ? rateSuffixes : amountSuffixes;
}

export { isRate, suffixesOf };
