/* The two runs compared, and the way to swap them. */

import { Button, Label } from "@basis/ui";
import { ArrowLeftRightIcon } from "lucide-react";
import { useId } from "react";
import type { ReactElement } from "react";

import type { RunSummary } from "#api/client.ts";
import { RunSelect } from "#runs/run-picker.tsx";

interface RunPairProps {
  readonly runs: readonly RunSummary[];
  readonly base: number;
  readonly compare: number;
  readonly onChange: (pair: { readonly base: number; readonly compare: number }) => void;
}

function RunPair({ runs, base, compare, onChange }: RunPairProps): ReactElement {
  const id = useId();
  return (
    <div className="flex flex-wrap items-end gap-3">
      <div className="flex w-80 flex-col gap-1.5">
        <Label htmlFor={`${id}-base`}>Base</Label>
        <RunSelect
          id={`${id}-base`}
          onChange={(chosen) => {
            onChange({ base: chosen, compare });
          }}
          runs={runs}
          value={base}
        />
      </div>
      <Button
        onClick={() => {
          onChange({ base: compare, compare: base });
        }}
        variant="outline"
      >
        <ArrowLeftRightIcon data-icon="inline-start" />
        Swap
      </Button>
      <div className="flex w-80 flex-col gap-1.5">
        <Label htmlFor={`${id}-compare`}>Compare</Label>
        <RunSelect
          id={`${id}-compare`}
          onChange={(chosen) => {
            onChange({ base, compare: chosen });
          }}
          runs={runs}
          value={compare}
        />
      </div>
    </div>
  );
}

export { RunPair };
