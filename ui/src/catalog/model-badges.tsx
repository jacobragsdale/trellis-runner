/* A model's mandate and direction, and what else sets it apart. */

import { Badge } from "@basis/ui";
import type { ReactElement } from "react";

import type { Direction, Mandate } from "#api/client.ts";
import { directionLabels, mandateLabels } from "#format/labels.ts";

interface ModelBadgesProps {
  readonly mandate: Mandate;
  readonly direction: Direction;
}

function ModelBadges({ mandate, direction }: ModelBadgesProps): ReactElement {
  return (
    <>
      <Badge variant="info">{mandateLabels[mandate]}</Badge>
      <Badge variant="neutral">{directionLabels[direction]}</Badge>
    </>
  );
}

export { ModelBadges };
