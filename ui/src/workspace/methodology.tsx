/* How a model decides, in the words of its spec, and what it is made of. */

import {
  Badge,
  Button,
  DescriptionList,
  InfoIcon,
  Popover,
  PopoverContent,
  PopoverHeader,
  PopoverTitle,
  PopoverTrigger,
} from "@basis/ui";
import type { ReactElement } from "react";

import type { ModelDetail } from "#api/client.ts";
import { capabilitiesOf } from "#catalog/capabilities.ts";

function Methodology({ model }: { readonly model: ModelDetail }): ReactElement {
  const { view_spec: spec, summary } = model;
  return (
    <Popover>
      <PopoverTrigger render={<Button size="sm" variant="ghost" />}>
        <InfoIcon data-icon="inline-start" />
        How it decides
      </PopoverTrigger>
      <PopoverContent align="start" className="w-120">
        <PopoverHeader>
          <PopoverTitle>{spec.title}</PopoverTitle>
        </PopoverHeader>
        <p className="text-sm font-medium">{spec.summary}</p>
        <p className="text-sm">{spec.methodology}</p>
        <div className="flex flex-wrap gap-1.5">
          {capabilitiesOf(summary).map((capability) => (
            <Badge key={capability} variant="outline">
              {capability}
            </Badge>
          ))}
        </div>
        <DescriptionList
          items={[
            { description: summary.owner, term: "Owner" },
            { description: summary.contact, term: "Contact" },
            { description: model.as_of_date, term: "Data as of" },
          ]}
        />
      </PopoverContent>
    </Popover>
  );
}

export { Methodology };
