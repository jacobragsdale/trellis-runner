/* One headline number: what it is, with its explanation beside the name; the number; and one line on what to read it
 * against. Every card is three lines high, whatever it holds, so that a row of them is one band. */

import {
  Button,
  Card,
  CardContent,
  InfoIcon,
  Skeleton,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from "@basis/ui";
import type { ReactElement, ReactNode } from "react";

import type { ValueFormat } from "#api/client.ts";

import { Figure } from "./figure.tsx";
import type { StatusTone } from "./labels.ts";
import { moveText, moveTone, moveWords } from "./moves.ts";
import type { Move } from "./moves.ts";

const moveInks: Readonly<Record<StatusTone, string>> = {
  destructive: "font-medium text-destructive",
  info: "text-info",
  neutral: "text-muted-foreground",
  success: "font-medium text-success",
  warning: "text-warning",
};

/** How far a number moved, in the ink of whether that is good, which a screen reader hears as a word. */
function Moved({ format, ...move }: Move & { readonly format: ValueFormat }): ReactElement | null {
  const { before, after } = move;
  if (before === null || after === null) {
    return null;
  }
  const tone = moveTone(move);
  return (
    <span className={cn("whitespace-nowrap tabular-nums", moveInks[tone])} data-tone={tone}>
      {after === before ? "No change" : moveText(after - before, format)}
      {after === before ? null : <span className="sr-only">{moveWords[tone]}</span>}
    </span>
  );
}

function Help({ label, children }: { readonly label: string; readonly children: string }) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={<Button aria-label={`About ${label}`} size="icon-xs" variant="ghost" />}
      >
        <InfoIcon />
      </TooltipTrigger>
      <TooltipContent className="max-w-72">{children}</TooltipContent>
    </Tooltip>
  );
}

interface HeadlineCardProps {
  readonly name: string;
  readonly label: string;
  readonly help?: string | undefined;
  readonly value: number | null;
  readonly format: ValueFormat;
  readonly loading?: boolean;
  /** What to read the number against: a limit, what it was, or nothing. */
  readonly children?: ReactNode;
}

function HeadlineCard({
  name,
  label,
  help = "",
  value,
  format,
  loading = false,
  children,
}: HeadlineCardProps): ReactElement {
  return (
    <Card className="min-w-0" data-metric={name} size="sm">
      <CardContent>
        <div className="flex h-6 items-center gap-1 text-xs text-muted-foreground">
          <span className="min-w-0 truncate font-medium" title={label}>
            {label}
          </span>
          {help === "" ? null : <Help label={label}>{help}</Help>}
        </div>
        <div className="flex h-11 items-center font-display text-2xl leading-none font-(--font-weight-heading)">
          {loading ? (
            <Skeleton className="h-6 w-24" />
          ) : (
            <Figure format={format} headline value={value} />
          )}
        </div>
        <div className="flex min-h-7 flex-wrap items-center gap-x-1.5 text-xs whitespace-nowrap text-muted-foreground">
          {children}
        </div>
      </CardContent>
    </Card>
  );
}

/** The row the cards stand in: as many to a line as fit, all of one width. */
function HeadlineRow({ children }: { readonly children: ReactNode }): ReactElement {
  return (
    <section
      aria-label="Headline numbers"
      className="grid grid-cols-(--kpi-columns) gap-3"
      style={{ "--kpi-columns": "repeat(auto-fit, minmax(9.25rem, 1fr))" }}
    >
      {children}
    </section>
  );
}

export { HeadlineCard, HeadlineRow, Moved };
