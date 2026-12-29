/* The ways to look at a panel its spec declares: a segmented switch for a few, a list for more. */

import { NativeSelect, NativeSelectOption, ToggleGroup, ToggleGroupItem } from "@basis/ui";
import type { ReactElement } from "react";

import type { Perspective } from "#spec/layouts.ts";

/** The most a switch shows side by side before their names crowd the panel's title out. */
const sideBySide = 2;

interface PerspectiveSwitchProps {
  readonly title: string;
  readonly perspectives: readonly Pick<Perspective, "id" | "label">[];
  readonly current: string;
  readonly onChange: (id: string) => void;
}

function PerspectiveSwitch({
  title,
  perspectives,
  current,
  onChange,
}: PerspectiveSwitchProps): ReactElement | null {
  if (perspectives.length < 2) {
    return null;
  }
  if (perspectives.length > sideBySide) {
    return (
      <NativeSelect
        aria-label={`Perspective of ${title}`}
        onChange={(event) => {
          onChange(event.currentTarget.value);
        }}
        size="sm"
        value={current}
      >
        {perspectives.map(({ id, label }) => (
          <NativeSelectOption key={id} value={id}>
            {label}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    );
  }
  return (
    // A pressed item has the colour of the band it stands in, so the switch brings the card's.
    <span className="inline-flex rounded-md bg-card">
      <ToggleGroup
        aria-label={`Perspective of ${title}`}
        onValueChange={(value) => {
          if (value !== null) {
            onChange(value);
          }
        }}
        size="sm"
        spacing={0}
        value={current}
        variant="outline"
      >
        {perspectives.map(({ id, label }) => (
          <ToggleGroupItem key={id} value={id}>
            {label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    </span>
  );
}

export { PerspectiveSwitch };
