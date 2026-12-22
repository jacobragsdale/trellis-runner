/* The ledger of paper orders, from every model's runs. */

import {
  Button,
  ButtonLink,
  Card,
  CardContent,
  Label,
  MetricStrip,
  NativeSelect,
  NativeSelectOption,
  Num,
  Page,
  QueryState,
  SearchInput,
  Tabs,
  TabsList,
  TabsTrigger,
  ToggleGroup,
  ToggleGroupItem,
} from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { useListModels, useListOrders } from "#api/client.ts";
import type { Order, Side } from "#api/client.ts";
import { useDebounced } from "#format/debounced.ts";
import { plural } from "#format/labels.ts";
import { Pager } from "#format/pager.tsx";
import { valueText } from "#format/value-text.ts";
import { CancelOrders } from "#orders/cancel-orders.tsx";
import { OrderTable } from "#orders/order-table.tsx";

const pageSize = 50;
const none: ReadonlyMap<number, Order> = new Map();

function OrdersPage(): ReactElement {
  const search = useSearch({ from: "/orders" });
  const navigate = useNavigate({ from: "/orders" });
  const { model, page = 1, q = "", side, status = "Active" } = search;
  const [chosen, setChosen] = useState(none);
  const [asked, setAsked] = useState<readonly Order[]>([]);
  const settled = useDebounced(q.trim());
  const models = useListModels();
  const entries = models.data?.data ?? [];
  const orders = useListOrders(
    {
      limit: pageSize,
      offset: (page - 1) * pageSize,
      status,
      ...(model === undefined ? {} : { model_id: model }),
      ...(side === undefined ? {} : { side }),
      ...(settled === "" ? {} : { search: settled }),
    },
    { query: { placeholderData: keepPreviousData } },
  );
  const totals = orders.data?.data;
  const set = (changes: Partial<typeof search>): void => {
    // What was marked under other filters is out of sight, so it is not kept to be cancelled by surprise.
    setChosen(none);
    void navigate({
      replace: true,
      resetScroll: false,
      search: (held) => ({ ...held, page: undefined, ...changes }),
    });
  };
  return (
    <Page
      description="Paper orders sent from the blotters. Nothing here has left the studio."
      title="Orders"
    >
      <MetricStrip
        metrics={[
          {
            key: "active",
            label: "Active orders",
            value: <Num value={totals?.active_count} />,
          },
          {
            key: "gross",
            label: "Active gross face",
            value: valueText(totals?.active_gross_face_usd, {
              abbreviate: "millions",
              decimals: 2,
              kind: "currency",
            }),
          },
          {
            key: "net",
            label: "Active estimated net cash",
            value: valueText(totals?.active_est_net_usd, {
              abbreviate: "millions",
              decimals: 2,
              kind: "currency",
              signed: true,
            }),
          },
          {
            key: "cancelled",
            label: "Cancelled",
            value: <Num value={totals?.cancelled_count} />,
          },
        ]}
      />
      <div className="flex flex-wrap items-center gap-3">
        <SearchInput
          aria-label="Search orders"
          className="w-72"
          onValueChange={(text) => {
            set({ q: text === "" ? undefined : text });
          }}
          placeholder="Portfolio, bond or issuer"
          size="sm"
          value={q}
        />
        <Label htmlFor="orders-model">Model</Label>
        <NativeSelect
          id="orders-model"
          onChange={(event) => {
            const picked = event.currentTarget.value;
            set({ model: picked === "" ? undefined : picked });
          }}
          size="sm"
          value={model ?? ""}
        >
          <NativeSelectOption value="">Every model</NativeSelectOption>
          {entries.map((entry) => (
            <NativeSelectOption key={entry.model_id} value={entry.model_id}>
              {entry.short_title}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <ToggleGroup
          aria-label="Side"
          onValueChange={(picked: Side | "all" | null) => {
            if (picked !== null) {
              set({ side: picked === "all" ? undefined : picked });
            }
          }}
          size="sm"
          spacing={0}
          value={side ?? "all"}
          variant="outline"
        >
          <ToggleGroupItem value="all">Both sides</ToggleGroupItem>
          <ToggleGroupItem value="Buy">Buy</ToggleGroupItem>
          <ToggleGroupItem value="Sell">Sell</ToggleGroupItem>
        </ToggleGroup>
        {chosen.size === 0 ? null : (
          <span className="ml-auto flex items-center gap-2">
            <span className="text-sm text-muted-foreground">
              {chosen.size} {plural("order", chosen.size)} chosen
            </span>
            <Button
              onClick={() => {
                setAsked([...chosen.values()]);
              }}
              size="sm"
              variant="destructive"
            >
              Cancel selected
            </Button>
          </span>
        )}
      </div>
      <Tabs
        onValueChange={(next: "Active" | "Cancelled" | null) => {
          if (next !== null) {
            set({ status: next === "Active" ? undefined : next });
          }
        }}
        value={status}
      >
        <TabsList variant="line">
          <TabsTrigger value="Active">
            <span>
              Active (<Num value={totals?.active_count ?? 0} />)
            </span>
          </TabsTrigger>
          <TabsTrigger value="Cancelled">
            <span>
              Cancelled (<Num value={totals?.cancelled_count ?? 0} />)
            </span>
          </TabsTrigger>
        </TabsList>
      </Tabs>
      <QueryState
        emptyDescription="Orders come from a run's blotter. Try other filters, or place one there."
        emptyAction={
          <ButtonLink render={<Link to="/runs" />} size="sm" variant="outline">
            Choose a run to trade
          </ButtonLink>
        }
        emptyTitle={`No ${status.toLowerCase()} orders`}
        isEmpty={({ items }) => items.length === 0}
        query={orders}
      >
        {({ items, filtered_count: count }) => (
          <Card size="sm">
            <CardContent>
              <div className="flex flex-col gap-3">
                <OrderTable
                  chosen={chosen}
                  modelName={(id) =>
                    entries.find(({ model_id: held }) => held === id)?.short_title ?? id
                  }
                  onCancel={setAsked}
                  onChoose={setChosen}
                  orders={items}
                />
                <Pager
                  count={count}
                  noun="orders"
                  onPage={(next) => {
                    set({ page: next });
                  }}
                  page={page}
                  pageSize={pageSize}
                />
              </div>
            </CardContent>
          </Card>
        )}
      </QueryState>
      <CancelOrders
        onCancelled={() => {
          setAsked([]);
          setChosen(none);
        }}
        onClose={() => {
          setAsked([]);
        }}
        orders={asked}
      />
    </Page>
  );
}

export { OrdersPage };
