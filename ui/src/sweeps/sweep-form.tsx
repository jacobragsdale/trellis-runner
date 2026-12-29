/* The form that starts a sweep. */

import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Checkbox,
  ErrorAlert,
  Label,
  NativeSelect,
  NativeSelectOption,
  PlusIcon,
  ToggleGroup,
  ToggleGroupItem,
  XIcon,
} from "@basis/ui";
import { useNavigate } from "@tanstack/react-router";
import { useId, useState } from "react";
import type { ReactElement } from "react";

import { runnerMode, submissionHeaders } from "#runner.ts";
import type { CreateSweepMutationVariables } from "#api/client.ts";
import { createSweep, getCreateSweepMutationKey, useCreateSweep } from "#api/client.ts";
import type { ParamFieldSpec, RunSummary, ViewSpec } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { AmountField, unreadable } from "#format/amount-field.tsx";
import { plural } from "#format/labels.ts";
import { entryText, paramText } from "#format/value-text.ts";
import type { DraftValue } from "#launch/draft.ts";
import { atPath } from "#launch/draft.ts";
import { suffixesOf } from "#launch/suffixes.ts";
import { RunSelect } from "#runs/run-picker.tsx";

import { heldBack, mostVariants, planFor, sweepRequestOf, sweepable, valuesOf } from "./plan.ts";
import type { SweepPlan } from "./plan.ts";
import { useSweepsChanged } from "./queries.ts";

interface ValuesProps {
  readonly field: ParamFieldSpec;
  readonly values: SweepPlan["values"];
  readonly onChange: (values: SweepPlan["values"]) => void;
}

/** The options of a param that takes one of a few. */
function OptionValues({ field, values, onChange }: ValuesProps): ReactElement {
  const chosen = new Set(values.map(({ value }) => value));
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2">
      {(field.options ?? []).map((option, id) => (
        <Label key={option.value}>
          <Checkbox
            checked={chosen.has(option.value)}
            onCheckedChange={(checked) => {
              onChange(
                checked
                  ? [...values, { id: id + mostVariants, value: option.value }]
                  : values.filter(({ value }) => value !== option.value),
              );
            }}
          />
          {option.label}
        </Label>
      ))}
    </div>
  );
}

/** The numbers of a param that takes any. */
function NumberValues({ field, values, onChange }: ValuesProps): ReactElement {
  const next = values.reduce((most, { id }) => (id > most ? id : most), 0) + 1;
  const [unread] = values.flatMap(({ value }) =>
    typeof value === "string" ? (unreadable(value, suffixesOf(field)) ?? []) : [],
  );
  return (
    <div className="flex flex-wrap items-start gap-3">
      {values.map(({ id, value }, place) => (
        <div className="flex w-37 items-center gap-1" key={id}>
          <AmountField
            aria-label={`Value ${String(place + 1)} of ${field.label}`}
            className="flex-1"
            invalid={typeof value === "string"}
            onValueChange={(typed) => {
              onChange(values.map((held) => (held.id === id ? { id, value: typed } : held)));
            }}
            suffixes={suffixesOf(field)}
            value={typeof value === "boolean" ? null : value}
            written={(amount) => entryText(amount, field.format)}
          />
          <Button
            aria-label={`Take value ${String(place + 1)} away`}
            onClick={() => {
              onChange(values.filter((held) => held.id !== id));
            }}
            size="icon-sm"
            variant="ghost"
          >
            <XIcon />
          </Button>
        </div>
      ))}
      <Button
        disabled={values.length >= mostVariants}
        onClick={() => {
          onChange([...values, { id: next, value: null }]);
        }}
        size="sm"
        variant="outline"
      >
        <PlusIcon data-icon="inline-start" />
        Add a value
      </Button>
      {unread === undefined ? null : (
        <p className="basis-full text-xs text-destructive" role="alert">
          {unread}
        </p>
      )}
    </div>
  );
}

function GridFields({
  spec,
  plan,
  base,
  onChange,
}: {
  readonly spec: ViewSpec;
  readonly plan: SweepPlan;
  readonly base: RunSummary | undefined;
  readonly onChange: (changes: Partial<SweepPlan>) => void;
}): ReactElement {
  const id = useId();
  const fields = sweepable(spec);
  const field = fields.find(({ name }) => name === plan.param);
  const held: unknown = field === undefined ? undefined : atPath(base?.params ?? {}, field.name);
  const change = (values: readonly { readonly id: number; readonly value: DraftValue }[]): void => {
    onChange({ values });
  };
  return (
    <>
      <div className="flex max-w-sm flex-col gap-1.5">
        <Label htmlFor={id}>Param to vary</Label>
        <NativeSelect
          className="w-full"
          id={id}
          onChange={(event) => {
            const param = event.currentTarget.value;
            onChange({ param, values: valuesOf(fields.find(({ name }) => name === param)) });
          }}
          value={plan.param}
        >
          {fields.map(({ name, label }) => (
            <NativeSelectOption key={name} value={name}>
              {label}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      {field === undefined ? null : (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">
            Values to solve{" "}
            {base === undefined ? null : (
              <span className="font-normal text-muted-foreground">
                {base.code} has {paramText(field, held)}
              </span>
            )}
          </legend>
          {field.control === "select" ? (
            <OptionValues field={field} onChange={change} values={plan.values} />
          ) : (
            <NumberValues field={field} onChange={change} values={plan.values} />
          )}
          <p className="text-xs text-muted-foreground">{field.help}</p>
        </fieldset>
      )}
    </>
  );
}

function PresetFields({
  spec,
  plan,
  onChange,
}: {
  readonly spec: ViewSpec;
  readonly plan: SweepPlan;
  readonly onChange: (changes: Partial<SweepPlan>) => void;
}): ReactElement {
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-2 text-sm font-medium">Presets to solve</legend>
      {spec.presets.map(({ id, label, description }) => (
        <Label key={id}>
          <Checkbox
            checked={plan.presets.includes(id)}
            onCheckedChange={(checked) => {
              onChange({
                presets: spec.presets
                  .map((preset) => preset.id)
                  .filter((each) => (each === id ? checked : plan.presets.includes(each))),
              });
            }}
          />
          <span className="flex flex-col gap-0.5">
            {label}
            <span className="text-xs font-normal text-muted-foreground">{description}</span>
          </span>
        </Label>
      ))}
    </fieldset>
  );
}

interface SweepFormProps {
  readonly spec: ViewSpec;
  /** The model's solved runs, any of which a sweep may start from. */
  readonly runs: readonly RunSummary[];
  readonly baseId: number | undefined;
  readonly onBase: (runId: number) => void;
}

function SweepForm({ spec, runs, baseId, onBase }: SweepFormProps): ReactElement {
  const id = useId();
  const navigate = useNavigate();
  const sweepsChanged = useSweepsChanged();
  const [plan, setPlan] = useState(() => planFor(spec));
  const base = runs.find((run) => run.id === baseId) ?? runs[0];
  const press = useOnePress(getCreateSweepMutationKey());
  const start = useCreateSweep({
    mutation: {
      ...(runnerMode
        ? {
            mutationFn: (input: CreateSweepMutationVariables) =>
              createSweep(input.data, submissionHeaders(input)),
          }
        : {}),
      meta: { errorToast: false },
      onSuccess: async ({ data: receipt }) => {
        void sweepsChanged();
        await navigate({
          params: { modelId: receipt.model_id, sweepId: receipt.id },
          to: "/models/$modelId/sweeps/$sweepId",
        });
      },
    },
  });
  const change = (changes: Partial<SweepPlan>): void => {
    setPlan((held) => ({ ...held, ...changes }));
  };
  const reason = heldBack(spec, plan, base?.id);
  const count = plan.mode === "grid" ? plan.values.length : plan.presets.length;
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>New sweep</CardTitle>
        <CardDescription>
          Solves a saved run&apos;s own inputs again under each set of params, to see what a choice
          costs.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-5">
          <div className="flex flex-wrap items-end gap-5">
            <div className="flex w-96 flex-col gap-1.5">
              <Label htmlFor={id}>Run to start from</Label>
              <RunSelect id={id} onChange={onBase} runs={runs} value={base?.id} />
            </div>
            <ToggleGroup
              aria-label="What varies"
              onValueChange={(mode) => {
                if (mode !== null) {
                  change({ mode });
                }
              }}
              spacing={0}
              value={plan.mode}
              variant="outline"
            >
              <ToggleGroupItem value="grid">One param</ToggleGroupItem>
              <ToggleGroupItem value="presets">Presets</ToggleGroupItem>
            </ToggleGroup>
          </div>
          {plan.mode === "grid" ? (
            <GridFields base={base} onChange={change} plan={plan} spec={spec} />
          ) : (
            <PresetFields onChange={change} plan={plan} spec={spec} />
          )}
          <ErrorAlert error={start.error} />
          <div>
            <Button
              disabled={reason !== undefined}
              disabledReason={reason}
              onClick={() => {
                if (base !== undefined) {
                  press(() => {
                    start.mutate({ data: sweepRequestOf(plan, base.id) });
                  });
                }
              }}
              pending={start.isPending}
            >
              Sweep {count} {plural("variant", count)}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export { SweepForm };
