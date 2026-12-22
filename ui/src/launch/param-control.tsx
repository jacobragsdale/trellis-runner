/* One param's control, as its spec describes it: a slider with a field beside it, a field alone, a switch or a list. */

import {
  AmountInput,
  Button,
  NativeSelect,
  NativeSelectOption,
  Switch,
  Undo2Icon,
} from "@basis/ui";
import { useId } from "react";
import type { ReactElement } from "react";

import type { ParamFieldSpec } from "#api/client.ts";
import { paramText } from "#format/value-text.ts";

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

/** The field that takes a number. A rate is typed with its unit, `4.6%` or `460bp`. */
function NumberInput({
  id,
  describedBy,
  field,
  value,
  invalid,
  onChange,
}: InputProps): ReactElement {
  return (
    <div className="flex w-32 items-center gap-1.5">
      <AmountInput
        aria-describedby={describedBy}
        aria-invalid={invalid}
        className="flex-1"
        id={id}
        onValueChange={onChange}
        size="sm"
        suffixes={suffixesOf(field)}
        value={typeof value === "boolean" ? null : value}
      />
      {isRate(field) || field.unit === null || field.unit === undefined ? null : (
        <span aria-hidden="true" className="w-6 text-xs text-muted-foreground">
          {field.unit}
        </span>
      )}
    </div>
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
      {errors.map((error) => (
        <p className="text-xs text-destructive" key={error} role="alert">
          {error}
        </p>
      ))}
    </div>
  );
}

export { ParamControl };
