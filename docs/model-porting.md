# Porting to work

Every place that must change is marked `PORT:` in the code. This lists them in the order to do them. Find any that are
missing here with `git grep -n PORT:`.

1. **Package sources**: `pyproject.toml`. Replace the two path sources, `../trellis` and `../fi-core`, with the internal
   package index, then run `uv lock`. In `ui/`, `package.json` takes `@basis/ui` from the tarball in
   `../basis-ui-dist`: give its version on the internal npm registry, name that registry in `.npmrc`, take the note out of
   `pnpm-workspace.yaml`, then run `npx vp install`. Behind a proxy that inspects TLS, set `UV_SYSTEM_CERTS=1` for uv, and
   `NODE_EXTRA_CA_CERTS` to the firm's root certificate for npm and Playwright.
2. **Ownership**: `examples/src/trellis_examples/meta.py`. Name the team, contact and alert channel. Every model takes its `Meta`
   from here.
3. **Environments**: `environments.toml`. Add an environment for each stage, with three things: a `warehouse` source, an
   `order_staging` destination and a shared `snapshot_root`. Keep `local` as it is; the tests use it. Give passwords as
   `${VAR}`, never in the file. Then set `FI_ENVIRONMENT` in `.env`.
4. **Warehouse views**: `examples/src/trellis_examples/datasets/source.py`. Each dataset reads one view, named after it, in the
   schema `contoso`, with a column per field of its row and an `as_of_date`. Create those views, or give a dataset its
   own query with an alias per column. Every query is T-SQL; portfolio ids are passed as a JSON array to `OPENJSON`.
5. **Discount curve**: `examples/src/trellis_examples/market/institutional.py`. The AA corporate curve that values pension benefits
   and policy cash flows is made up. `inst_ldi`, `ins_new_money` and `ins_alm_rebal` read it as the dataset
   `discount_curve`; load the actuary's.
6. **Market curves**: `examples/src/trellis_examples/market/curves.py`. The Treasury and muni curves only make fixtures. Change them
   if the fixtures should look like another date, then regenerate.
7. **Tax lots and recent trades**: `examples/src/trellis_examples/market/muni_accounts.py`. The harvester needs *every* trade in the
   client's household for 30 days each side, in `tlh_trades`, or its wash-sale check is only as good as what it was given.
8. **Parallax's layout check**: `examples/tests/test_parallax_layouts.py`. Point it at the installed package.
9. In `worker/src/trellis_worker/__main__.py` and `worker/src/trellis_worker/results/catalog.py`, configure the
   approved dated book and data loader. Replace the fixture date check in `src/api.rs` when those are ready.
10. Configure the identity provider in `src/api.rs` and `ui/src/sign-in.ts`. Review model, portfolio and order permissions.
11. Review the PostgreSQL migrations in `src/schema.sql`, the Job template and the [AKS checklist](porting.md).
12. The policy in `worker/src/trellis_worker/results/orders.py` checks paper tickets. `src/actions.rs` only records
    and cancels them. A future trading integration needs separate approval, venue reconciliation and audit controls.
13. Use the deployment name for the environment badge in `ui/src/shell/shell.tsx`.
14. Configure the Chromium source in `ui/playwright.config.ts` for the internal network.

## Not verified from here

- SQL Server and Oracle data sources require representative queries, authorizations and validation against the work book.
- Windows sign-in, Citrix browser performance and Azure DevOps package feeds require tests on the internal network.
- AKS requires tests with the approved identity, admission policies, storage and actual workloads.
- Order routing has no implementation. The synthetic tests exercise a paper ledger.

## Confirm before relying on a result

These are choices, not placeholders, and someone who owns the subject should agree with each.

- **C-1 factors** in `quant/ratings.py` are the NAIC's for life insurers since year-end 2021. Property and health insurers
  have others. The portfolio adjustment for the number of issuers, and tax and covariance, are not applied.
- **IMR or AVR** in `quant/ratings.py::goes_to_avr`. The default is the rule in force in 2026: a move of more than one
  NAIC designation sends the whole gain or loss to the AVR. `reserve_rule="category_2028"` is the rule adopted for 2028.
- **State tax rates** in `market/munis.py::STATE_TAX` are top rates that only make fixtures. A run uses the `state_rate`
  in each client's row.
- **"Substantially identical"** in `muni_tlh`: the same issuer with a like coupon and maturity. The IRS does not define
  it, so use the firm's own policy.
- **Order guardrails** are each model's `blotter`: sides, lot, least trade and price tolerance. They check a ticket against
  its proposal, and not against today's holdings, limits or prices, which routing must check again.
- **Net cash of an order** takes its share of the proposal's accrued interest, and moves the price with its limit.
- **Expected loss, impact and spread** numbers in `market/` are made up. Load the desk's own.
