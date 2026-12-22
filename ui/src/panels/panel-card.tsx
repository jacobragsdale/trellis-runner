/* The card every panel sits in: its title and what to look for, its own controls, and a body of the height its spec
 * asks for. Its width is the spec's span of the page's twelve columns. */

import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@basis/ui";
import type { ReactElement, ReactNode } from "react";

import type { PanelSpec } from "#api/client.ts";

/** Each height a spec can ask for. */
const heights = { lg: "29rem", md: "24rem", sm: "18rem", xl: "37rem" } as const;

interface PanelCardProps {
  readonly panel: PanelSpec;
  readonly actions?: ReactNode;
  /** Whether the body takes the height it needs rather than fill the one the spec asks for. */
  readonly grows?: boolean;
  /** How many rows with a name each the body draws, for one that needs to be taller than its spec asks to fit them. */
  readonly rows?: number;
  readonly children: ReactNode;
}

/** The height that leaves each row room for its name, under the card's title and over the chart's own axis. */
function heightFor(rows: number, asked: string): string {
  return `max(${asked}, calc(${String(rows)} * 1.05rem + 11rem))`;
}

function PanelCard({
  panel,
  actions,
  grows = false,
  rows = 0,
  children,
}: PanelCardProps): ReactElement {
  const place = {
    "--panel-height": heightFor(rows, heights[panel.height ?? "md"]),
    "--panel-span": panel.span ?? 6,
  };
  const card = (
    <Card className="min-h-0 flex-1" size="sm">
      <CardHeader variant="band">
        <CardTitle>{panel.title}</CardTitle>
        {panel.subtitle === undefined || panel.subtitle === "" ? null : (
          <CardDescription>{panel.subtitle}</CardDescription>
        )}
        {actions === undefined ? null : <CardAction>{actions}</CardAction>}
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col">{children}</CardContent>
    </Card>
  );
  return grows ? (
    <div
      className="flex min-h-(--panel-height) flex-col xl:col-span-(--panel-span)"
      data-panel={panel.id}
      style={place}
    >
      {card}
    </div>
  ) : (
    // The card is as tall as the tallest beside it. Its canvas is laid out inside that height and has no say in it.
    <div
      className="relative min-h-(--panel-height) xl:col-span-(--panel-span)"
      data-panel={panel.id}
      style={place}
    >
      <div className="absolute inset-0 flex flex-col">{card}</div>
    </div>
  );
}

export { PanelCard };
