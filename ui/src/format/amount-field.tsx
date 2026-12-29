/* A field for one number, one line high whatever is typed. While it has the focus it holds what the user types, `5.5mm`
 * or `460bp`; once left it writes the number out in full, `5,500,000` or `4.60%`, which says how it was read without a
 * second line to say it on. Who shows what is wrong with it, and where, is the caller's to say. */

import { InputGroup, InputGroupAddon, InputGroupInput, parseAmount } from "@basis/ui";
import type { ReactElement } from "react";
import { useState } from "react";

/** What a field holds: a number, nothing, or text that is no number yet. */
type Entry = number | string | null;

type Suffixes = Readonly<Record<string, number>>;

interface AmountFieldProps {
  readonly value: Entry;
  readonly onValueChange: (value: Entry) => void;
  /** The number as the field writes it once left. The field must read it back as the same number. */
  readonly written: (value: number) => string;
  readonly suffixes: Suffixes;
  readonly invalid?: boolean;
  /** What the number counts, for one whose text does not say: `$` stands before it and `yrs` after. */
  readonly unit?: string | undefined;
  readonly id?: string | undefined;
  readonly className?: string | undefined;
  readonly "aria-label"?: string | undefined;
  readonly "aria-describedby"?: string | undefined;
}

/** What the text says: nothing, the number it reads as, or itself. */
function entryOf(text: string, suffixes: Suffixes): Entry {
  if (text.trim() === "") {
    return null;
  }
  const reading = parseAmount(text, suffixes);
  return reading.ok ? reading.value : text;
}

/** Why an entry is no number, in a sentence, or undefined for one that is or is empty. */
function unreadable(value: Entry, suffixes: Suffixes): string | undefined {
  if (typeof value !== "string") {
    return undefined;
  }
  const reading = parseAmount(value, suffixes);
  return reading.ok ? undefined : reading.reason;
}

function AmountField({
  value,
  onValueChange,
  written,
  suffixes,
  invalid,
  unit,
  id,
  className,
  ...labels
}: AmountFieldProps): ReactElement {
  const [typed, setTyped] = useState<string>();
  const shown = value === null ? "" : typeof value === "string" ? value : written(value);
  return (
    <InputGroup className={className} size="sm">
      <InputGroupInput
        {...labels}
        aria-invalid={invalid}
        autoComplete="off"
        className="text-right"
        id={id}
        inputMode="text"
        onBlur={() => {
          setTyped(undefined);
        }}
        onChange={(event) => {
          setTyped(event.target.value);
          onValueChange(entryOf(event.target.value, suffixes));
        }}
        spellCheck={false}
        value={typed ?? shown}
      />
      {unit === undefined ? null : (
        <InputGroupAddon align={unit === "$" ? "inline-start" : "inline-end"} aria-hidden="true">
          {unit}
        </InputGroupAddon>
      )}
    </InputGroup>
  );
}

export { AmountField, unreadable };
export type { Entry };
