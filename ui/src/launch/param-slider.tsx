/* A slider for a param whose spec asks for one. `@basis/ui` has no slider, so this is Base UI's, which the rest of its
 * controls are built on, drawn with the theme's tokens. It always sits beside a field that takes the number itself. */

import { Slider } from "@base-ui/react/slider";
import type { ReactElement } from "react";

interface ParamSliderProps {
  /** The param's label, which names the slider: the field beside it has the visible one. */
  readonly label: string;
  readonly value: number;
  readonly min: number;
  readonly max: number;
  readonly step: number;
  /** The value as its control writes it, for a screen reader. */
  readonly text: string;
  readonly onChange: (value: number) => void;
}

function ParamSlider({
  label,
  value,
  min,
  max,
  step,
  text,
  onChange,
}: ParamSliderProps): ReactElement {
  return (
    <Slider.Root max={max} min={min} onValueChange={onChange} step={step} value={value}>
      <Slider.Control className="flex h-5 w-full touch-none items-center select-none">
        <Slider.Track className="h-1 w-full rounded-full bg-muted ring-1 ring-border">
          <Slider.Indicator className="rounded-full bg-primary" />
          <Slider.Thumb
            aria-label={label}
            className="size-4 rounded-full border border-primary bg-card shadow-sm outline-none focus-visible:outline-solid focus-visible:outline focus-visible:outline-offset-(--focus-offset) focus-visible:outline-ring"
            getAriaValueText={() => text}
          />
        </Slider.Track>
      </Slider.Control>
    </Slider.Root>
  );
}

export { ParamSlider };
