/* The form that starts a release check: a model, a candidate of it, the saved runs to solve again, and who reviews. */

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
  QueryState,
} from "@basis/ui";
import { useNavigate } from "@tanstack/react-router";
import { useId, useState } from "react";
import type { ReactElement } from "react";

import {
  getStartReleaseCheckMutationKey,
  startReleaseCheck,
  useGetReleaseOptions,
  useListModels,
  useStartReleaseCheck,
} from "#api/client.ts";
import type {
  ModelSummary,
  ReleaseOptions,
  ReleaseSavedRun,
  StartReleaseCheckMutationVariables,
} from "#api/client.ts";
import { submissionHeaders } from "#api/idempotency.ts";
import { useOnePress } from "#api/one-press.ts";
import { plural, runCode } from "#format/labels.ts";

/** The latest run of each of the latest days, as many as the model asks for. */
function suggested(runs: readonly ReleaseSavedRun[], count: number): readonly number[] {
  const days = new Map<string, number>();
  for (const { id, as_of_date: day } of runs) {
    days.set(day, Math.max(id, days.get(day) ?? 0));
  }
  return [...days]
    .toSorted(([one], [other]) => other.localeCompare(one))
    .slice(0, count)
    .map(([, id]) => id);
}

interface ChoiceProps {
  readonly label: string;
  readonly value: string;
  readonly options: readonly { readonly value: string; readonly label: string }[];
  readonly onChange: (value: string) => void;
}

function Choice({ label, value, options, onChange }: ChoiceProps): ReactElement {
  const id = useId();
  return (
    <div className="flex w-72 flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect
        className="w-full"
        id={id}
        onChange={(event) => {
          onChange(event.currentTarget.value);
        }}
        value={value}
      >
        {options.map((option) => (
          <NativeSelectOption key={option.value} value={option.value}>
            {option.label}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    </div>
  );
}

function reasonAgainst(options: ReleaseOptions, chosen: readonly number[]): string | undefined {
  if (options.candidates.length === 0) {
    return "This model has no candidate version to check.";
  }
  if (options.saved_runs.length === 0) {
    return "You have no saved run of this model on the live version.";
  }
  if (options.reviewers.length === 0) {
    return "Nobody is set up to review releases.";
  }
  return chosen.length === 0 ? "Choose at least one saved run." : undefined;
}

function StartForm({
  modelId,
  options,
}: {
  readonly modelId: string;
  readonly options: ReleaseOptions;
}): ReactElement {
  const navigate = useNavigate();
  const [candidate, setCandidate] = useState(options.candidates.at(-1)?.version ?? "");
  const [reviewer, setReviewer] = useState(options.reviewers[0] ?? "");
  const [chosen, setChosen] = useState(suggested(options.saved_runs, options.suggested_count));
  const press = useOnePress(getStartReleaseCheckMutationKey());
  const start = useStartReleaseCheck({
    mutation: {
      meta: { errorToast: false },
      mutationFn: ({ data }: StartReleaseCheckMutationVariables) =>
        startReleaseCheck(data, submissionHeaders(data)),
      onSuccess: async ({ data: receipt }) => {
        await navigate({ params: { checkId: receipt.id }, to: "/release-checks/$checkId" });
      },
    },
  });
  const reason = reasonAgainst(options, chosen);
  return (
    <div className="flex flex-col gap-4">
      {options.candidates.length === 0 || options.saved_runs.length === 0 ? (
        <p className="text-sm text-muted-foreground">{reason}</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-4">
            <Choice
              label={`Candidate, against live ${options.live.version}`}
              onChange={setCandidate}
              options={options.candidates.map(({ version }) => ({
                label: version,
                value: version,
              }))}
              value={candidate}
            />
            <Choice
              label="Reviewer"
              onChange={setReviewer}
              options={options.reviewers.map((name) => ({ label: name, value: name }))}
              value={reviewer}
            />
          </div>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-sm font-medium">Saved runs to solve again</legend>
            <div className="flex max-h-60 flex-col gap-2 overflow-y-auto">
              {options.saved_runs.map((run) => (
                <Label key={run.id}>
                  <Checkbox
                    checked={chosen.includes(run.id)}
                    onCheckedChange={(checked) => {
                      setChosen(
                        checked ? [...chosen, run.id] : chosen.filter((each) => each !== run.id),
                      );
                    }}
                  />
                  {run.as_of_date} · {runCode(run.id)} · {run.label ?? "Run"}, {run.portfolio_count}{" "}
                  portfolios
                </Label>
              ))}
            </div>
          </fieldset>
        </>
      )}
      <ErrorAlert error={start.error} />
      <div>
        <Button
          disabled={reason !== undefined}
          disabledReason={reason}
          onClick={() => {
            press(() => {
              start.mutate({
                data: { candidate, model_id: modelId, reviewer, run_ids: [...chosen] },
              });
            });
          }}
          pending={start.isPending}
        >
          Check {chosen.length} saved {plural("run", chosen.length)}
        </Button>
      </div>
    </div>
  );
}

function Starting({ models }: { readonly models: readonly ModelSummary[] }): ReactElement {
  const [modelId, setModelId] = useState(models[0]?.model_id ?? "");
  const options = useGetReleaseOptions({ model_id: modelId });
  return (
    <div className="flex flex-col gap-4">
      <Choice
        label="Model"
        onChange={setModelId}
        options={models.map((model) => ({ label: model.short_title, value: model.model_id }))}
        value={modelId}
      />
      <QueryState query={options}>
        {(held) => <StartForm key={modelId} modelId={modelId} options={held} />}
      </QueryState>
    </div>
  );
}

function StartCheck({ startable }: { readonly startable: readonly string[] }): ReactElement {
  const models = useListModels();
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>New release check</CardTitle>
        <CardDescription>
          Solves saved runs again on a candidate version, on the inputs they had.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {startable.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No model has a candidate version. Whoever runs this service registers one.
          </p>
        ) : (
          <QueryState query={models}>
            {(held) => (
              <Starting models={held.filter(({ model_id: id }) => startable.includes(id))} />
            )}
          </QueryState>
        )}
      </CardContent>
    </Card>
  );
}

export { StartCheck };
