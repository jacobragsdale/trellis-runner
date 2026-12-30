/* A saved day and a portfolio of the reviewer's choosing, solved on the candidate with a param changed. */

import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ErrorAlert,
  Label,
  NativeSelect,
  NativeSelectOption,
  QueryState,
  Spinner,
} from "@basis/ui";
import { useId, useState } from "react";
import type { ReactElement } from "react";

import {
  getStartTrialMutationKey,
  startTrial,
  useGetCandidateModel,
  useGetTrialSource,
  useStartTrial,
} from "#api/client.ts";
import type {
  ReleaseCheck,
  ReleaseTrial,
  StartTrialMutationVariables,
  TrialSource,
  ViewSpec,
} from "#api/client.ts";
import { submissionHeaders } from "#api/idempotency.ts";
import { useOnePress } from "#api/one-press.ts";
import { paramText } from "#format/value-text.ts";
import { changedBetween, draftOf, fieldsOf } from "#launch/draft.ts";
import { ParamGroups } from "#launch/param-groups.tsx";
import { isActive } from "#runs/active.ts";

import { DifferenceDetail } from "./difference-detail.tsx";
import { useCheckChanged, useTrial } from "./queries.ts";

function Tried({
  spec,
  trial,
}: {
  readonly spec: ViewSpec;
  readonly trial: ReleaseTrial;
}): ReactElement {
  const { result, error } = trial;
  if (isActive(trial.status)) {
    return (
      <Alert variant="info">
        <Spinner aria-hidden="true" />
        <AlertTitle>
          {trial.status === "Queued"
            ? "Waiting for a Job slot. It runs after the work ahead of it."
            : `Solving ${trial.portfolio_id} on the candidate`}
        </AlertTitle>
      </Alert>
    );
  }
  if (result === null) {
    return (
      <Alert variant="destructive">
        <AlertTitle>The candidate could not solve it</AlertTitle>
        <AlertDescription>
          {error === null || error.fields.length === 0
            ? (error?.message ?? trial.message)
            : error.fields.map((field) => (
                <p key={field.path.join(".")}>
                  {fieldsOf(spec).find(({ name }) => name === field.path.join("."))?.label ??
                    field.path.join(".")}
                  : {field.message}
                </p>
              ))}
        </AlertDescription>
      </Alert>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="text-sm">
        <p className="font-medium">
          {trial.portfolio_id} on {trial.as_of_date}, tried by {trial.by}
        </p>
        <p className="text-muted-foreground">
          {result.param_diffs.length === 0
            ? "No parameter changed. "
            : `${result.param_diffs
                .map(({ name, label, format, base, compare }) => {
                  const options = fieldsOf(spec).find((field) => field.name === name)?.options;
                  const field = { format, ...(options === undefined ? {} : { options }) };
                  return `${label} from ${paramText(field, base)} to ${paramText(field, compare)}`;
                })
                .join("; ")}. `}
          Compared with what the live version saved, so it shows the version&apos;s change and your
          parameters&apos; together.
        </p>
      </div>
      <DifferenceDetail detail={result.difference} spec={spec} />
    </div>
  );
}

function TrialResult({
  checkId,
  trialId,
  spec,
}: {
  readonly checkId: number;
  readonly trialId: number;
  readonly spec: ViewSpec;
}): ReactElement {
  const trial = useTrial(checkId, trialId);
  return (
    <section aria-label="Trial result" aria-live="polite">
      <QueryState query={trial}>{(held) => <Tried spec={spec} trial={held} />}</QueryState>
    </section>
  );
}

interface TrialFormProps {
  readonly check: ReleaseCheck;
  readonly source: TrialSource;
  readonly spec: ViewSpec;
  readonly onStarted: (trialId: number) => void;
}

function TrialForm({ check, source, spec, onStarted }: TrialFormProps): ReactElement {
  const id = useId();
  const baseline = draftOf(spec, source.params);
  const [params, setParams] = useState(baseline);
  const [portfolio, setPortfolio] = useState(source.portfolios[0]?.portfolio_id ?? "");
  const changed = useCheckChanged(check.id);
  const press = useOnePress(getStartTrialMutationKey());
  const start = useStartTrial({
    mutation: {
      meta: { errorToast: false },
      mutationFn: (input: StartTrialMutationVariables) =>
        startTrial(input.checkId, input.data, submissionHeaders(input.data)),
      onSuccess: async ({ data: receipt }) => {
        onStarted(receipt.id);
        await changed();
      },
    },
  });
  return (
    <div className="flex flex-col gap-4">
      <div className="flex max-w-sm flex-col gap-1.5">
        <Label htmlFor={id}>Portfolio</Label>
        <NativeSelect
          className="w-full"
          id={id}
          onChange={(event) => {
            setPortfolio(event.currentTarget.value);
          }}
          value={portfolio}
        >
          {source.portfolios.map(({ portfolio_id: held }) => (
            <NativeSelectOption key={held} value={held}>
              {held}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <ParamGroups
        baseline={baseline}
        onChange={(name, value) => {
          setParams((held) => ({ ...held, [name]: value }));
        }}
        params={params}
        spec={spec}
      />
      <ErrorAlert error={start.error} />
      <div className="flex items-center gap-3">
        <Button
          onClick={() => {
            press(() => {
              start.mutate({
                checkId: check.id,
                data: {
                  params: { ...params },
                  portfolio_id: portfolio,
                  run_id: source.run_id,
                },
              });
            });
          }}
          pending={start.isPending}
        >
          Run on {check.candidate.version}
        </Button>
        <span className="text-xs text-muted-foreground">
          {changedBetween(baseline, params).length} changed from the saved run
        </span>
      </div>
    </div>
  );
}

function Trying({
  check,
  spec,
}: {
  readonly check: ReleaseCheck;
  readonly spec: ViewSpec;
}): ReactElement {
  const id = useId();
  const [run, setRun] = useState(check.saved_runs.at(-1)?.run_id ?? 0);
  const [trial, setTrial] = useState(check.trials[0]?.id);
  const source = useGetTrialSource(check.id, run, { query: { staleTime: "static" } });
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      {check.sign_off === null ? (
        <div className="flex flex-col gap-4">
          <div className="flex max-w-sm flex-col gap-1.5">
            <Label htmlFor={id}>Saved day</Label>
            <NativeSelect
              className="w-full"
              id={id}
              onChange={(event) => {
                setRun(Number(event.currentTarget.value));
              }}
              value={String(run)}
            >
              {check.saved_runs.map((day) => (
                <NativeSelectOption key={day.run_id} value={String(day.run_id)}>
                  {day.as_of_date}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <QueryState query={source}>
            {(held) => (
              <TrialForm
                check={check}
                key={held.run_id}
                onStarted={setTrial}
                source={held}
                spec={spec}
              />
            )}
          </QueryState>
        </div>
      ) : null}
      <div className="flex min-w-0 flex-col gap-4">
        {check.trials.length === 0 ? null : (
          <div className="flex flex-wrap gap-2">
            {check.trials.map((each) => (
              <Button
                aria-pressed={each.id === trial}
                key={each.id}
                onClick={() => {
                  setTrial(each.id);
                }}
                size="sm"
                variant={each.id === trial ? "secondary" : "outline"}
              >
                {each.portfolio_id}, trial {each.id}
              </Button>
            ))}
          </div>
        )}
        {trial === undefined ? (
          <p className="text-sm text-muted-foreground">Nothing tried yet.</p>
        ) : (
          <TrialResult checkId={check.id} spec={spec} trialId={trial} />
        )}
      </div>
    </div>
  );
}

function TryIt({ check }: { readonly check: ReleaseCheck }): ReactElement {
  const model = useGetCandidateModel(check.id, { query: { staleTime: "static" } });
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Try it yourself</CardTitle>
        <CardDescription>
          Pick a saved day and a portfolio, change a parameter and run it on the candidate. It
          solves that portfolio alone, and does not change the verdict.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <QueryState query={model}>
          {({ view_spec: spec }) => <Trying check={check} spec={spec} />}
        </QueryState>
      </CardContent>
    </Card>
  );
}

export { TryIt };
