/* The card every panel sits in: its title and what to look for, its own controls, and a body of the height its spec
 * asks for. Its width is the spec's span of the page's twelve columns. */

import {
  Badge,
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  FunnelIcon,
  cn,
} from "@basis/ui";
import { MousePointerClickIcon } from "lucide-react";
import type { ReactElement, ReactNode } from "react";

import type { PanelSpec } from "#api/client.ts";

import type { PanelFilter } from "./cross-filter.ts";

/** Each height a spec can ask for. */
const heights = { lg: "29rem", md: "24rem", sm: "18rem", xl: "37rem" } as const;

interface PanelCardProps {
  readonly panel: PanelSpec;
  readonly actions?: ReactNode;
  /** Whether the body takes the height it needs rather than fill the one the spec asks for. */
  readonly grows?: boolean;
  /** What the panel has to do with the tab's cross-filters. */
  readonly filter?: PanelFilter;
  /** How many rows with a name each the body draws, for one that needs to be taller than its spec asks to fit them. */
  readonly rows?: number;
  readonly children: ReactNode;
}

/** The height that leaves each row room for its name, under the card's title and over the chart's own axis. */
function heightFor(rows: number, asked: string): string {
  return `max(${asked}, calc(${String(rows)} * 1.05rem + 11rem))`;
}

/** How the panel narrows the others: by a click on what it draws, or from the menu in its corner. */
function Cue({ filter }: { readonly filter: PanelFilter | undefined }): ReactElement | null {
  if (filter?.by === undefined) {
    return null;
  }
  const { by, chooses } = filter;
  const Icon = by === "menu" ? FunnelIcon : MousePointerClickIcon;
  return (
    <span
      className="inline-flex items-center gap-1 font-sans text-xs font-normal whitespace-nowrap text-muted-foreground"
      data-cue={by}
    >
      <Icon aria-hidden="true" className="size-3" />
      {by === "menu" ? `Filter by ${chooses} from the menu` : `Click a ${by} to filter`}
    </span>
  );
}

function PanelCard({
  panel,
  actions,
  filter,
  grows = false,
  rows = 0,
  children,
}: PanelCardProps): ReactElement {
  const place = {
    "--panel-height": heightFor(rows, heights[panel.height ?? "md"]),
    "--panel-span": panel.span ?? 6,
  };
  const subtitle = panel.subtitle ?? "";
  const card = (
    <Card className="min-h-0 flex-1" size="sm">
      <CardHeader variant="band">
        <CardTitle>
          <span className="flex flex-wrap items-center gap-x-3">
            {panel.title}
            {/* One or the other, so that a choice elsewhere never adds a line here and moves what is below. */}
            {filter?.narrowed === true ? (
              <Badge variant="info">Filtered</Badge>
            ) : (
              <Cue filter={filter} />
            )}
          </span>
        </CardTitle>
        {subtitle === "" ? null : <CardDescription>{subtitle}</CardDescription>}
        {actions === undefined ? null : <CardAction>{actions}</CardAction>}
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col">{children}</CardContent>
    </Card>
  );
  // The panel a choice was made in is ringed, so that it can be told from those the choice narrows.
  const chosen = cn(
    "rounded-xl motion-safe:transition-shadow",
    filter?.chosen === true && "ring-2 ring-ring",
  );
  return grows ? (
    <div
      className={cn("flex flex-col xl:col-span-(--panel-span)", chosen)}
      data-panel={panel.id}
      style={place}
    >
      {card}
    </div>
  ) : (
    // The card is as tall as the tallest beside it. Its canvas is laid out inside that height and has no say in it.
    <div
      className={cn("relative min-h-(--panel-height) xl:col-span-(--panel-span)", chosen)}
      data-panel={panel.id}
      style={place}
    >
      <div className="absolute inset-0 flex flex-col">{card}</div>
    </div>
  );
}

export { PanelCard };
