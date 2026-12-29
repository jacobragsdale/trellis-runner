/* The model's params in the groups its spec puts them in, each of which folds. */

import { Badge, ChevronDownIcon } from "@basis/ui";
import type { ReactElement } from "react";

import type { ParamProblem, ViewSpec } from "#api/client.ts";

import { changedBetween } from "./draft.ts";
import type { DraftParams, DraftValue } from "./draft.ts";
import { ParamControl } from "./param-control.tsx";

interface ParamGroupsProps {
  readonly spec: ViewSpec;
  readonly params: DraftParams;
  readonly baseline: DraftParams;
  readonly problems: readonly ParamProblem[];
  readonly onChange: (name: string, value: DraftValue) => void;
}

function ParamGroups({
  spec,
  params,
  baseline,
  problems,
  onChange,
}: ParamGroupsProps): ReactElement {
  const changed = new Set(changedBetween(baseline, params));
  return (
    <div className="flex flex-col gap-3">
      {spec.params_ui.map((group) => {
        const count = group.fields.filter(({ name }) => changed.has(name)).length;
        const wrong = group.fields.some(({ name }) => problems.some(({ field }) => field === name));
        return (
          <details
            className="group/params rounded-lg border border-border"
            key={group.id}
            open={group.collapsed !== true || wrong || undefined}
          >
            <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 select-none">
              <span className="-rotate-90 text-muted-foreground group-open/params:rotate-0">
                <ChevronDownIcon className="size-4" />
              </span>
              <span className="text-sm font-semibold">{group.title}</span>
              {count === 0 ? null : <Badge variant="info">{count} changed</Badge>}
            </summary>
            <div className="flex flex-col gap-4 border-t border-border px-3 py-3">
              {group.description === undefined || group.description === "" ? null : (
                <p className="text-xs text-muted-foreground">{group.description}</p>
              )}
              {group.fields.map((field) => (
                <ParamControl
                  baseline={baseline[field.name] ?? null}
                  errors={problems
                    .filter((problem) => problem.field === field.name)
                    .map(({ message }) => message)}
                  field={field}
                  key={field.name}
                  onChange={(value) => {
                    onChange(field.name, value);
                  }}
                  value={params[field.name] ?? null}
                />
              ))}
            </div>
          </details>
        );
      })}
    </div>
  );
}

export { ParamGroups };
