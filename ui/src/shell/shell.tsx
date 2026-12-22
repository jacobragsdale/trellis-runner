/* The studio's shell: AppShell, whose sidebar holds the three pages and every model, and whose palette opens any of
 * them by name. */

import { AppShell, LandmarkIcon } from "@basis/ui";
import type { PaletteCommand } from "@basis/ui";
import { useNavigate } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useListModels } from "#api/client.ts";
import { mandateLabels } from "#format/labels.ts";

import { ModelEntries } from "./model-entries.tsx";

function useModelCommands(): readonly PaletteCommand[] {
  const models = useListModels();
  const navigate = useNavigate();
  return (models.data?.data ?? []).map((model) => ({
    group: "Open a model",
    icon: LandmarkIcon,
    id: `open-${model.model_id}`,
    keywords: [model.title, mandateLabels[model.mandate], ...model.tags],
    label: model.short_title,
    run: () => {
      void navigate({ params: { modelId: model.model_id }, to: "/models/$modelId" });
    },
  }));
}

function Shell(): ReactElement {
  return (
    // PORT: name the environment this deployment is, `qa` or `prod`, at work.
    <AppShell
      appName="Trellis Studio"
      commands={useModelCommands()}
      environment="dev"
      sidebarSections={<ModelEntries />}
    />
  );
}

export { Shell };
