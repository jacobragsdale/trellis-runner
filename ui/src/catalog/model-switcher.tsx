/* Every other model, one click from the page of any. */

import {
  Button,
  ChevronsUpDownIcon,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useListModels } from "#api/client.ts";
import { directionLabels, mandateLabels, mandates } from "#format/labels.ts";

function ModelSwitcher({ modelId }: { readonly modelId: string }): ReactElement {
  const models = useListModels();
  const entries = models.data?.data ?? [];
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button disabled={entries.length === 0} size="sm" variant="ghost" />}
      >
        Switch model
        <ChevronsUpDownIcon data-icon="inline-end" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        {mandates.map((mandate) => (
          <DropdownMenuGroup key={mandate}>
            <DropdownMenuLabel>{mandateLabels[mandate]}</DropdownMenuLabel>
            {entries
              .filter((model) => model.mandate === mandate)
              .map((model) => (
                <DropdownMenuItem
                  disabled={model.model_id === modelId}
                  key={model.model_id}
                  render={<Link params={{ modelId: model.model_id }} to="/models/$modelId" />}
                >
                  <span className="flex-1">{model.short_title}</span>
                  <span className="text-xs text-muted-foreground">
                    {directionLabels[model.direction]}
                  </span>
                </DropdownMenuItem>
              ))}
          </DropdownMenuGroup>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export { ModelSwitcher };
