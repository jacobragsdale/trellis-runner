/* A number as a spec's `ValueFormat` says it reads, as text: for a label, a chip, an option or a name a screen reader
 * says. `Figure` shows the same number in the page. A percentage or a spread is a fraction, as everywhere in the API. */

import { numberText } from "@basis/ui";
import { roundToTick } from "@basis/ui/numbers";

import type { ColumnSpec, ParamFieldSpec, ValueFormat } from "#api/client.ts";

const hundred = 100;
const basisPoints = 10_000;

/** A value the API has for a param: its JSON, of which the controls write only these. */
type ParamInput = boolean | number | string;

/** A format's abbreviation as the number components write it. */
const abbreviations = { billions: "B", millions: "M", thousands: "K" } as const;

type Abbreviation = (typeof abbreviations)[keyof typeof abbreviations];

function abbreviationOf({ abbreviate }: ValueFormat): Abbreviation | undefined {
  return abbreviate === null || abbreviate === undefined ? undefined : abbreviations[abbreviate];
}

/** What stands for a number there is none of. */
const missing = "—";

/** An amount of dollars, its sign before the symbol. */
function dollars(value: number, format: ValueFormat): string {
  const text = numberText(value < 0 ? -value : value, {
    abbreviate: abbreviationOf(format),
    decimals: format.decimals,
  });
  return `${value < 0 ? "-" : ""}$${text}`;
}

function unsigned(value: number, format: ValueFormat): string {
  const decimals = format.decimals ?? 2;
  switch (format.kind) {
    case "currency": {
      return dollars(value, format);
    }
    case "percent": {
      return `${numberText(value * hundred, { decimals })}%`;
    }
    case "bps": {
      return `${numberText(value * basisPoints, { decimals })} bp`;
    }
    case "years": {
      return `${numberText(value, { decimals })} yrs`;
    }
    case "ratio": {
      return `${numberText(value, { decimals })}x`;
    }
    case "integer":
    case "number": {
      return numberText(value, {
        abbreviate: abbreviationOf(format),
        decimals:
          format.kind === "integer" &&
          (format.abbreviate === null || format.abbreviate === undefined)
            ? 0
            : decimals,
      });
    }
    default: {
      return format.kind satisfies never;
    }
  }
}

/** The number as text, with a plus sign on a gain when the format, or the caller, asks for one. */
function valueText(value: number | null | undefined, format: ValueFormat, signed = false): string {
  if (value === null || value === undefined) {
    return missing;
  }
  const text = unsigned(value, format);
  // A gain that rounds to nothing takes no sign, as the number components have it.
  return (signed || format.signed === true) && value > 0 && /[1-9]/u.test(text) ? `+${text}` : text;
}

/** The finest part of its unit a field writes, which leaves out what a double adds: 4.6 and not 4.6000000000000005. */
const finest = 1e-8;

/** The number as a field that takes it writes it: in its format, without the unit a field does not read, and with as many
 * more decimals as the number has. */
function entryText(value: number, format: ValueFormat | null | undefined): string {
  const { kind = "number", decimals = 0 } = format ?? {};
  const scale = kind === "percent" ? hundred : kind === "bps" ? basisPoints : 1;
  const scaled = roundToTick(value * scale, finest);
  const [, held = ""] = String(scaled).split(".");
  const least = kind === "currency" || kind === "integer" ? 0 : (decimals ?? 0);
  const shown = numberText(scaled, { decimals: held.length < least ? least : held.length });
  return kind === "percent" ? `${shown}%` : kind === "bps" ? `${shown}bp` : shown;
}

/** A dataset column's format, which is written for Parallax, as the page's own. */
function columnFormat(column: Pick<ColumnSpec, "dtype" | "format"> | undefined): ValueFormat {
  const format = column?.format;
  return {
    abbreviate: format?.abbreviate ?? null,
    decimals: format?.decimals ?? (column?.dtype === "int" ? 0 : 2),
    kind: format?.percent === true ? "percent" : format?.bps === true ? "bps" : "number",
  };
}

/** Whether a JSON value is one a control writes. */
function isParamInput(value: unknown): value is ParamInput {
  return typeof value === "number" || typeof value === "string" || typeof value === "boolean";
}

/** A param's value as its control writes it: `4.60%`, `AA-`, `On`. */
function paramText(
  field: Pick<ParamFieldSpec, "format"> & { readonly options?: ParamFieldSpec["options"] },
  value: unknown,
): string {
  if (typeof value === "boolean") {
    return value ? "On" : "Off";
  }
  if (typeof value === "number") {
    return field.format === null || field.format === undefined
      ? numberText(value)
      : valueText(value, field.format);
  }
  if (typeof value === "string") {
    return field.options?.find((option) => option.value === value)?.label ?? value;
  }
  return value === null || value === undefined ? missing : JSON.stringify(value);
}

export { abbreviationOf, columnFormat, entryText, isParamInput, missing, paramText, valueText };
export type { ParamInput };
