import { runnerMode } from "#runner.ts";
/* A model in the catalogue: what it trades, for whom, and how its latest run came out. */

import {
  Badge,
  ButtonLink,
  Card,
  CardAction,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
  Num,
  TextLink,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { ModelEntry } from "#api/client.ts";
import { plural } from "#format/labels.ts";

import { capabilitiesOf } from "./capabilities.ts";
import { LatestRun } from "./latest-run.tsx";
import { ModelBadges } from "./model-badges.tsx";

/** What a user does with a model from the catalogue. */
function ModelActions({ model }: { readonly model: ModelEntry }): ReactElement {
  const params = { modelId: model.model_id };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <ButtonLink render={<Link params={params} to="/models/$modelId" />} size="sm">
        Open workspace
      </ButtonLink>
      <ButtonLink
        render={<Link params={params} search={{ launch: "new" }} to="/models/$modelId" />}
        size="sm"
        variant="outline"
      >
        New run
      </ButtonLink>
      {runnerMode ? null : (
        <ButtonLink
          render={<Link params={params} to="/models/$modelId/diff" />}
          size="sm"
          variant="outline"
        >
          Compare
        </ButtonLink>
      )}
    </div>
  );
}

function ModelCard({ model }: { readonly model: ModelEntry }): ReactElement {
  return (
    <Card data-model={model.model_id} size="sm">
      <CardHeader>
        <CardTitle>
          <TextLink render={<Link params={{ modelId: model.model_id }} to="/models/$modelId" />}>
            {model.title}
          </TextLink>
        </CardTitle>
        <CardAction>
          <span className="flex gap-1.5">
            <ModelBadges direction={model.direction} mandate={model.mandate} />
          </span>
        </CardAction>
      </CardHeader>
      <CardContent className="flex-1">
        <div className="flex h-full flex-col gap-3">
          <p className="text-sm text-muted-foreground">{model.summary}</p>
          <div className="flex flex-wrap gap-1.5">
            {capabilitiesOf(model).map((capability) => (
              <Badge key={capability} variant="outline">
                {capability}
              </Badge>
            ))}
          </div>
          {/* At the foot, so that the numbers of the cards of a row stand in one line. */}
          <div className="mt-auto">
            {model.latest_run === null ? (
              <p className="text-sm text-muted-foreground">No runs yet.</p>
            ) : (
              <LatestRun model={model} run={model.latest_run} />
            )}
          </div>
        </div>
      </CardContent>
      <CardFooter className="justify-between">
        <ModelActions model={model} />
        <TextLink render={<Link search={{ model: model.model_id }} to="/runs" />}>
          <Num value={model.run_count} /> {plural("run", model.run_count)}
        </TextLink>
      </CardFooter>
    </Card>
  );
}

export { ModelCard };
