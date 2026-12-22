/* The model's presets, each a set of params with a name. One tight enough to turn some portfolios down says so. */

import { Badge, Button } from "@basis/ui";
import type { ReactElement } from "react";

import type { ParamPreset } from "#api/client.ts";

interface PresetPickerProps {
  readonly presets: readonly ParamPreset[];
  /** The preset the form's params are, exactly. */
  readonly current: string | undefined;
  readonly onChoose: (preset: ParamPreset) => void;
}

function PresetPicker({ presets, current, onChoose }: PresetPickerProps): ReactElement {
  const shown = presets.find(({ id }) => id === current);
  return (
    <section aria-label="Presets" className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {presets.map((preset) => (
          <Button
            aria-pressed={preset.id === current}
            key={preset.id}
            onClick={() => {
              onChoose(preset);
            }}
            size="sm"
            variant={preset.id === current ? "default" : "outline"}
          >
            {preset.label}
            {preset.expects_rejections === true ? <Badge variant="warning">Stress</Badge> : null}
          </Button>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        {shown === undefined ? "These params are no preset's." : shown.description}
        {shown?.expects_rejections === true
          ? " It is tight enough to turn some portfolios down, by design."
          : null}
      </p>
    </section>
  );
}

export { PresetPicker };
