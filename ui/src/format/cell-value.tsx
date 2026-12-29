/* A cell of a model's own column, whose spec says what it is called, how it reads and which way is good. */

import type { ReactElement } from "react";

import type { ColumnSpec, GoodDirection } from "#api/client.ts";

import { Figure } from "./figure.tsx";
import { changeTone } from "./labels.ts";
import { columnFormat, missing } from "./value-text.ts";

interface CellValueProps {
  readonly value: unknown;
  /** The column, as its dataset declares it. */
  readonly column: Pick<ColumnSpec, "dtype" | "format"> | undefined;
  readonly good?: GoodDirection | undefined;
}

/** A value from a run's table. Only a number below zero takes a colour, since most columns never cross it: a loss's, or
 * a gain's where less is better. */
function CellValue({ value, column, good = "neutral" }: CellValueProps): ReactElement {
  if (typeof value === "number") {
    const tone = value < 0 ? changeTone(value, good) : "neutral";
    const figure = <Figure format={columnFormat(column)} value={value} />;
    if (tone === "success") {
      return <span className="text-gain">{figure}</span>;
    }
    return tone === "destructive" ? <span className="text-loss">{figure}</span> : figure;
  }
  if (typeof value === "boolean") {
    return <span>{value ? "Yes" : "No"}</span>;
  }
  return typeof value === "string" && value !== "" ? (
    <span>{value}</span>
  ) : (
    <span className="text-muted-foreground">{missing}</span>
  );
}

export { CellValue };
