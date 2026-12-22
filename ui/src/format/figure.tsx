/* A number in the page, as a spec's `ValueFormat` says it reads. */

import { Bps, Money, Num, Pct } from "@basis/ui";
import type { ReactElement } from "react";

import type { ValueFormat } from "#api/client.ts";

import { abbreviationOf, missing, valueText } from "./value-text.ts";

interface FigureProps {
  readonly value: number | null | undefined;
  readonly format: ValueFormat;
}

/** The figure, in tabular digits. A signed one is written with its sign and takes no colour: which way is good is the
 * spec's to say, and the page's to show. */
function Figure({ value, format }: FigureProps): ReactElement {
  const decimals = format.decimals ?? 2;
  if (value === null || value === undefined) {
    return <span className="text-muted-foreground">{missing}</span>;
  }
  if (format.signed === true) {
    return <span className="whitespace-nowrap tabular-nums">{valueText(value, format)}</span>;
  }
  switch (format.kind) {
    case "currency": {
      return <Money abbreviate={abbreviationOf(format)} decimals={decimals} value={value} />;
    }
    case "percent": {
      return <Pct decimals={decimals} value={value} />;
    }
    case "bps": {
      return <Bps decimals={decimals} value={value} />;
    }
    case "years":
    case "ratio":
    case "integer":
    case "number": {
      return format.kind === "number" || format.kind === "integer" ? (
        <Num
          abbreviate={abbreviationOf(format)}
          decimals={format.kind === "integer" && format.abbreviate == null ? 0 : decimals}
          value={value}
        />
      ) : (
        <span className="whitespace-nowrap tabular-nums">{valueText(value, format)}</span>
      );
    }
    default: {
      return format.kind satisfies never;
    }
  }
}

export { Figure };
