import { runnerMode, submissionHeaders } from "#runner.ts";
/* The sheet that starts a run: from the model's presets, from a saved run's params, or as a replay of one on the data it
 * had. The form is the spec's `params_ui`, and the API checks it as it changes. */

import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  ErrorAlert,
  Input,
  Label,
  Num,
  Separator,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@basis/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useId, useState } from "react";
import type { ReactElement } from "react";

import { createRun, getCreateRunMutationKey, useCreateRun, validateParams } from "#api/client.ts";
import type { ModelDetail, ParamProblem, RunRequest, RunSummary, ViewSpec } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { useDebounced } from "#format/debounced.ts";
import { plural } from "#format/labels.ts";
import { useRunsChanged } from "#runs/queries.ts";

import { candidateOf, changedBetween, draftOf, fieldsOf, presetOf } from "./draft.ts";
import type { DraftParams, LaunchMode } from "./draft.ts";
import { ParamGroups } from "./param-groups.tsx";
import { PortfolioPicker } from "./portfolio-picker.tsx";
import { PresetPicker } from "./preset-picker.tsx";

interface LaunchFormProps {
  readonly model: ModelDetail;
  readonly mode: LaunchMode;
  /** The run a clone or a replay starts from. */
  readonly source: RunSummary | undefined;
}

interface Words {
  readonly title: string;
  readonly description: string;
}

function wordsOf({ mode, source, model }: LaunchFormProps): Words {
  const name = source === undefined ? "a run" : `${source.code}, ${source.label}`;
  switch (mode) {
    case "new": {
      return {
        description: `Solves ${model.view_spec.short_title} on the data of ${model.as_of_date}.`,
        title: "New run",
      };
    }
    case "clone": {
      return {
        description: `Starts from the params of ${name}, on the model's current data.`,
        title: "Clone and re-run",
      };
    }
    case "replay": {
      return {
        description: `Solves ${name} again on exactly the inputs it had, with any params you change here.`,
        title: "Replay a saved run",
      };
    }
    default: {
      return mode satisfies never;
    }
  }
}

/** The API's verdict on the params as they stand, a moment after the last change. */
function useVerdict(
  spec: ViewSpec,
  params: DraftParams,
): {
  readonly checking: boolean;
  readonly problems: readonly ParamProblem[];
  readonly error: unknown;
} {
  const settled = useDebounced(params);
  const verdict = useQuery({
    enabled: !runnerMode,
    placeholderData: keepPreviousData,
    queryFn: async ({ signal }) => validateParams(spec.model_id, candidateOf(settled), { signal }),
    queryKey: ["validate-params", spec.model_id, settled],
  });
  return {
    checking: !runnerMode && (settled !== params || verdict.isFetching),
    error: verdict.error,
    problems: verdict.data?.data.field_errors ?? [],
  };
}

/** What the API is asked for. Params are sent whole, so what was solved is what the form showed. A replay may not name
 * its portfolios: it solves its run's. */
function requestOf(
  { model, mode, source }: LaunchFormProps,
  params: DraftParams,
  { chosen, label }: { readonly chosen: readonly string[] | null; readonly label: string },
): RunRequest {
  const named = label.trim();
  return {
    model_id: model.view_spec.model_id,
    params: { ...params },
    ...(named === "" ? {} : { label: named }),
    ...(mode === "replay" && source !== undefined
      ? { replay_from_run_id: source.id }
      : chosen === null
        ? {}
        : { portfolios: [...chosen] }),
  };
}

/** The problems no field of the form can show: those between params, or of one it lacks. */
function ProblemList({
  spec,
  problems,
}: {
  readonly spec: ViewSpec;
  readonly problems: readonly ParamProblem[];
}): ReactElement | null {
  const known = new Set(fieldsOf(spec).map(({ name }) => name));
  const loose = problems.filter(({ field }) => !known.has(field));
  return loose.length === 0 ? null : (
    <Alert variant="destructive">
      <AlertTitle>These params do not go together</AlertTitle>
      <AlertDescription>
        {loose.map(({ field, message }) => (
          <p key={`${field} ${message}`}>{message}</p>
        ))}
      </AlertDescription>
    </Alert>
  );
}

function LaunchForm(props: LaunchFormProps): ReactElement {
  const { model, mode, source } = props;
  const spec = model.view_spec;
  const labelId = useId();
  const navigate = useNavigate();
  const runsChanged = useRunsChanged();
  const start = draftOf(spec, mode === "new" ? {} : (source?.params ?? {}));
  const [baseline, setBaseline] = useState(start);
  const [params, setParams] = useState(start);
  const [chosen, setChosen] = useState<readonly string[] | null>(null);
  const [label, setLabel] = useState("");
  const { checking, error: unchecked, problems } = useVerdict(spec, params);
  const press = useOnePress(getCreateRunMutationKey());
  const launch = useCreateRun({
    mutation: {
      meta: { errorToast: false },
      ...(runnerMode
        ? {
            mutationFn: ({ data }: { data: RunRequest }) =>
              createRun(data, submissionHeaders(data)),
          }
        : {}),
      onSuccess: async ({ data: receipt }) => {
        void runsChanged();
        await navigate({
          params: { modelId: receipt.model_id, runId: receipt.id },
          to: "/models/$modelId/runs/$runId",
        });
      },
    },
  });

  const replays = mode === "replay";
  const count = replays
    ? (source?.portfolio_count ?? 0)
    : (chosen?.length ?? model.portfolio_count);
  const noun = plural(spec.portfolio_noun ?? "portfolio", count);
  const refused =
    problems.length > 0
      ? "Put the params marked in red right first."
      : count === 0
        ? `Choose at least one ${spec.portfolio_noun ?? "portfolio"}.`
        : checking
          ? "Checking the params…"
          : undefined;
  return (
    <>
      <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-4 pb-4">
        <PresetPicker
          current={presetOf(spec, params)?.id}
          onChoose={(preset) => {
            const whole = draftOf(spec, preset.params);
            setBaseline(whole);
            setParams(whole);
          }}
          presets={spec.presets}
        />
        {replays ? (
          <p className="rounded-lg border border-border bg-muted px-3 py-2 text-xs text-muted-foreground">
            A replay solves the same <Num value={count} /> {noun} as {source?.code}. To solve
            others, clone it or start a new run.
          </p>
        ) : (
          <PortfolioPicker
            chosen={chosen}
            count={model.portfolio_count}
            onChange={setChosen}
            spec={spec}
          />
        )}
        <ErrorAlert error={unchecked} />
        <ProblemList problems={problems} spec={spec} />
        <ParamGroups
          baseline={baseline}
          onChange={(name, value) => {
            setParams((held) => ({ ...held, [name]: value }));
          }}
          params={params}
          problems={problems}
          spec={spec}
        />
      </div>
      <Separator />
      <SheetFooter>
        <ErrorAlert error={launch.error} />
        <div className="flex items-end gap-3">
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <Label htmlFor={labelId}>Label, if you want one</Label>
            <Input
              id={labelId}
              maxLength={120}
              onChange={(event) => {
                setLabel(event.currentTarget.value);
              }}
              placeholder={presetOf(spec, params)?.label ?? "Custom params"}
              value={label}
            />
          </div>
          <Button
            disabled={refused !== undefined}
            disabledReason={refused}
            onClick={() => {
              press(() => {
                launch.mutate({ data: requestOf(props, params, { chosen, label }) });
              });
            }}
            pending={launch.isPending}
          >
            {replays ? "Replay" : "Run"} <Num value={count} /> {noun}
          </Button>
        </div>
        <p aria-live="polite" className="text-xs text-muted-foreground">
          {changedBetween(baseline, params).length === 0 ? (
            "Nothing changed from where it started."
          ) : (
            <>
              <Num value={changedBetween(baseline, params).length} /> changed from where it started.
            </>
          )}
        </p>
      </SheetFooter>
    </>
  );
}

interface LaunchRunSheetProps {
  readonly model: ModelDetail;
  /** What the sheet starts; it is closed without one. */
  readonly mode: LaunchMode | undefined;
  readonly source: RunSummary | undefined;
  readonly onClose: () => void;
}

/** The sheet, open while `mode` says what it starts. A clone or a replay waits for its source run. */
function LaunchRunSheet({ model, mode, source, onClose }: LaunchRunSheetProps): ReactElement {
  const ready = mode !== undefined && (mode === "new" || source !== undefined);
  const words = ready ? wordsOf({ mode, model, source }) : undefined;
  return (
    <Sheet
      onOpenChange={(open) => {
        if (!open) {
          onClose();
        }
      }}
      open={ready}
    >
      <SheetContent className="data-[side=right]:sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{words?.title ?? "New run"}</SheetTitle>
          <SheetDescription>{words?.description ?? ""}</SheetDescription>
        </SheetHeader>
        {ready ? (
          <LaunchForm
            key={`${mode} ${String(source?.id)}`}
            mode={mode}
            model={model}
            source={source}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

export { LaunchRunSheet };
