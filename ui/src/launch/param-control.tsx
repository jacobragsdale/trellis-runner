/* One param's control, as its spec describes it: a slider with a field beside it, a field alone, a switch or a list. */

import { Button, NativeSelect, NativeSelectOption, Switch, Undo2Icon } from "@basis/ui";
import { useId } from "react";
import type { ReactElement } from "react";

import type { ParamFieldSpec } from "#api/client.ts";
import { AmountField, unreadable } from "#format/amount-field.tsx";
import { entryText, paramText } from "#format/value-text.ts";

import type { DraftValue } from "./draft.ts";
import { ParamSlider } from "./param-slider.tsx";
import { isRate, suffixesOf } from "./suffixes.ts";

interface ParamControlProps {
  readonly field: ParamFieldSpec;
  readonly value: DraftValue;
  /** What the form started from, to show a change against and go back to. */
  readonly baseline: DraftValue;
  /** What the API says is wrong with it. */
  readonly errors: readonly string[];
  readonly onChange: (value: DraftValue) => void;
}

interface InputProps {
  readonly id: string;
  readonly describedBy: string;
  readonly field: ParamFieldSpec;
  readonly value: DraftValue;
  readonly invalid: boolean;
  readonly onChange: (value: DraftValue) => void;
}

/** The field that takes a number. A rate is typed with its unit, `4.6%` or `460bp`, and reads as its spec writes it once
 * the field is left. */
function NumberInput({
  id,
  describedBy,
  field,
  value,
  invalid,
  onChange,
}: InputProps): ReactElement {
  return (
    <AmountField
      aria-describedby={describedBy}
      className="w-38"
      id={id}
      invalid={invalid}
      onValueChange={onChange}
      suffixes={suffixesOf(field)}
      unit={isRate(field) ? undefined : (field.unit ?? undefined)}
      value={typeof value === "boolean" ? null : value}
      written={(amount) => entryText(amount, field.format)}
    />
  );
}

function ControlInput(props: InputProps): ReactElement {
  const { id, describedBy, field, value, invalid, onChange } = props;
  switch (field.control) {
    case "toggle": {
      return (
        <Switch
          aria-describedby={describedBy}
          checked={value === true}
          id={id}
          onCheckedChange={onChange}
        />
      );
    }
    case "select": {
      return (
        <NativeSelect
          aria-describedby={describedBy}
          aria-invalid={invalid}
          id={id}
          onChange={(event) => {
            onChange(event.currentTarget.value);
          }}
          size="sm"
          value={String(value)}
        >
          {(field.options ?? []).map((option) => (
            <NativeSelectOption key={option.value} value={option.value}>
              {option.label}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      );
    }
    case "slider":
    case "number": {
      return <NumberInput {...props} />;
    }
    default: {
      return field.control satisfies never;
    }
  }
}

function ParamControl({
  field,
  value,
  baseline,
  errors,
  onChange,
}: ParamControlProps): ReactElement {
  const id = useId();
  const helpId = `${id}-help`;
  const { min, max } = field;
  // What the API refuses, once it has; a number that does not read as one says why in the field's own terms.
  const typed = typeof value === "string" && field.control !== "select";
  const unread = typed && errors.length > 0 ? unreadable(value, suffixesOf(field)) : undefined;
  const wrong = unread === undefined ? errors : [unread];
  const slides = field.control === "slider" && typeof min === "number" && typeof max === "number";
  return (
    <div className="flex flex-col gap-1" data-param={field.name}>
      <div className="flex min-h-8 items-center gap-3">
        <label className="min-w-0 flex-1 text-sm font-medium" htmlFor={id}>
          {field.label}
        </label>
        {value === baseline ? null : (
          <Button
            aria-label={`Put ${field.label} back to ${paramText(field, baseline)}`}
            onClick={() => {
              onChange(baseline);
            }}
            size="xs"
            variant="ghost"
          >
            <Undo2Icon data-icon="inline-start" />
            {paramText(field, baseline)}
          </Button>
        )}
        <ControlInput
          describedBy={helpId}
          field={field}
          id={id}
          invalid={errors.length > 0}
          onChange={onChange}
          value={value}
        />
      </div>
      {slides ? (
        <ParamSlider
          label={field.label}
          max={max}
          min={min}
          onChange={onChange}
          step={field.step ?? 1}
          text={paramText(field, value)}
          value={typeof value === "number" ? value : min}
        />
      ) : null}
      <p className="text-xs text-muted-foreground" id={helpId}>
        {field.help}
      </p>
      {wrong.map((error) => (
        <p className="text-xs text-destructive" key={error} role="alert">
          {error}
        </p>
      ))}
    </div>
  );
}

export { ParamControl };
