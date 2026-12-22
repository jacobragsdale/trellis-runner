/* The pages of a list the API sends a page at a time: which rows show, of how many, and the way to the others. */

import {
  Button,
  ChevronLeftIcon,
  ChevronRightIcon,
  ChevronsLeftIcon,
  ChevronsRightIcon,
  Num,
} from "@basis/ui";
import type { ReactElement } from "react";

interface PagerProps {
  /** The page showing, from 1. */
  readonly page: number;
  readonly pageSize: number;
  /** The rows that match, on every page. */
  readonly count: number;
  /** What the rows are, in the plural, such as "proposals". */
  readonly noun: string;
  readonly onPage: (page: number) => void;
}

function Pager({ page, pageSize, count, noun, onPage }: PagerProps): ReactElement {
  const last = Math.max(1, Math.ceil(count / pageSize));
  const step = (to: number, name: string, icon: ReactElement): ReactElement => (
    <Button
      aria-label={name}
      disabled={to < 1 || to > last || to === page}
      onClick={() => {
        onPage(to);
      }}
      size="icon-sm"
      variant="outline"
    >
      {icon}
    </Button>
  );
  return (
    <nav aria-label={`Pages of ${noun}`} className="flex flex-wrap items-center gap-2">
      <span aria-live="polite" className="text-xs text-muted-foreground tabular-nums">
        {count === 0 ? (
          `No ${noun}`
        ) : (
          <>
            <Num value={Math.min((page - 1) * pageSize + 1, count)} />–
            <Num value={Math.min(page * pageSize, count)} /> of <Num value={count} /> {noun}
          </>
        )}
      </span>
      {step(1, "First page", <ChevronsLeftIcon />)}
      {step(page - 1, "Previous page", <ChevronLeftIcon />)}
      {step(page + 1, "Next page", <ChevronRightIcon />)}
      {step(last, "Last page", <ChevronsRightIcon />)}
    </nav>
  );
}

export { Pager };
