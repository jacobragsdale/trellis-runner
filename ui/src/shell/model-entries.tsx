/* The models in the sidebar, by mandate, so that any of them is one click from any page. */

import {
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@basis/ui";
import { Link, useParams } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useListModels } from "#api/client.ts";
import { mandateLabels, mandates } from "#format/labels.ts";

function ModelEntries(): ReactElement | null {
  const models = useListModels();
  const { modelId } = useParams({ strict: false });
  const entries = models.data?.data;
  if (entries === undefined) {
    return null;
  }
  return (
    <>
      {mandates.map((mandate) => {
        const held = entries.filter((model) => model.mandate === mandate);
        return held.length === 0 ? null : (
          <SidebarGroup key={mandate}>
            <SidebarGroupLabel>{mandateLabels[mandate]}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {held.map((model) => (
                  <SidebarMenuItem key={model.model_id}>
                    <SidebarMenuButton
                      isActive={model.model_id === modelId}
                      render={<Link params={{ modelId: model.model_id }} to="/models/$modelId" />}
                    >
                      {model.short_title}
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        );
      })}
    </>
  );
}

export { ModelEntries };
