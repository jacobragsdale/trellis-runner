/* The layout of the pages that draw with Parallax: its engine's worker, started once for all of them, so that a table
 * one page loaded is there for the next. It loads with the first such page. */

import { ParallaxProvider } from "@basis/ui/analytics";
import { Outlet } from "@tanstack/react-router";
import type { ReactElement } from "react";

function DataLayout(): ReactElement {
  return (
    <ParallaxProvider prewarm>
      <Outlet />
    </ParallaxProvider>
  );
}

export { DataLayout };
