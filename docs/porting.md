# Porting to work

Every place that must change is marked `PORT:` in the code. This lists them in the order to do them. Find any that are
missing here with `git grep -n PORT:`.

1. **Package sources**: `pyproject.toml`. Replace the two path sources, `../trellis` and `../fi-core`, with the internal
   package index, then run `uv lock`. In `ui/`, `package.json` takes `@basis/ui` from the tarball in
   `../basis-ui-dist`: give its version on the internal npm registry, name that registry in `.npmrc`, take the note out of
   `pnpm-workspace.yaml`, then run `npx vp install`. Behind a proxy that inspects TLS, set `UV_SYSTEM_CERTS=1` for uv, and
   `NODE_EXTRA_CA_CERTS` to the firm's root certificate for npm and Playwright.
2. **Ownership**: `src/trellis_studio/meta.py`. Name the team, contact and alert channel. Every model takes its `Meta`
   from here.
3. **Environments**: `environments.toml`. Add an environment for each stage, with three things: a `warehouse` source, an
   `order_staging` destination and a shared `snapshot_root`. Keep `local` as it is; the tests use it. Give passwords as
   `${VAR}`, never in the file. Then set `FI_ENVIRONMENT` in `.env`.
4. **Warehouse views**: `src/trellis_studio/datasets/source.py`. Each dataset reads one view, named after it, in the
   schema `contoso`, with a column per field of its row and an `as_of_date`. Create those views, or give a dataset its
   own query with an alias per column. Every query is T-SQL; portfolio ids are passed as a JSON array to `OPENJSON`.
5. **Discount curve**: `src/trellis_studio/market/institutional.py`. The AA corporate curve that values pension benefits
   and policy cash flows is made up. `inst_ldi`, `ins_new_money` and `ins_alm_rebal` read it as the dataset
   `discount_curve`; load the actuary's.
6. **Market curves**: `src/trellis_studio/market/curves.py`. The Treasury and muni curves only make fixtures. Change them
   if the fixtures should look like another date, then regenerate.
7. **Tax lots and recent trades**: `src/trellis_studio/market/muni_accounts.py`. The harvester needs *every* trade in the
   client's household for 30 days each side, in `tlh_trades`, or its wash-sale check is only as good as what it was given.
8. **Parallax's layout check**: `tests/test_parallax_layouts.py`. Point it at the installed package.
9. **What a run reads**: `src/trellis_studio/worker.py`, `src/trellis_studio/api/runner.py` and `api/catalog.py`. Each run reads the model's fixture, and
   refuses any `as_of_date` but the fixture's. Drop `data=` from `trellis.run` and give it the environments file, as in
   step 3; read the portfolio listing for the date asked for; then take the date check out of `api/launch.py`.
10. **Sign-in and roles**: `src/trellis_studio/api/app.py`. There is none, so the server listens on 127.0.0.1 only. Put the
    firm's sign-in in front, pass who is asking to the routes, and decide who may run a model, order and cancel. Add that
    person to `runs`, `order_batches` and `compliance_audit` in `api/db.py`. In the frontend, `ui/src/sign-in.ts` signs
    everyone in as a guest: switch it to `windowsSignIn({ tokenUrl: ... })` once the API checks the token it brings.
11. **Records**: `src/trellis_studio/api/db.py`. SQLite in WAL mode suits one process on one machine with a local disk,
    never a network share. For more, keep `Database`'s methods and move the tables to the internal SQL Server: `BEGIN
    IMMEDIATE` becomes a serializable transaction, `RETURNING` becomes `OUTPUT`, and `uq_active_order` a filtered index.
    `casefold`, which the searches of runs and orders call, is a function `_connect` gives SQLite: give those columns a
    case-insensitive collation instead.
    The queue in `api/runner.py` is one process' own, so it must move to the database or a job runner at the same time.
12. **Order routing**: `src/trellis_studio/api/orders.py`. Orders are on paper: recorded, and sent nowhere. Send a batch on
    after it is recorded, never inside its transaction, with `batch_id` as the key that stops a resend; then add the
    statuses the venue answers with. The frontend's order page has a tab per status, in `ui/src/pages/orders.tsx`, and
    says that nothing has left the studio.
13. **Environment badge**: `ui/src/shell/shell.tsx`. The bar over every page says Development. Name the deployment.
14. **Browser tests**: `ui/playwright.config.ts`. They drive the Chromium that `npx playwright install chromium` downloads
    from the internet. Set `PLAYWRIGHT_DOWNLOAD_HOST` to an internal mirror, or give `use` the channel `msedge` for the
    browser already on the machine. They sign in as nobody: once step 10 is done, give them a test account.

## Not verified from here

Everything above was built and tested on one Linux machine, on synthetic data, with SQLite, a guest user and Chromium.
None of the following has been tried. Check each at work before anyone relies on it.

| What | What has been tested instead | How to check it |
| --- | --- | --- |
| **SQL Server and Oracle reads** (steps 3 and 4) | Every query reads a committed fixture. The T-SQL, `OPENJSON` included, has never reached a server | Run each model for one date in `dev`, then compare its inputs with the source's own counts |
| **Real holdings, lots and prices** (steps 5 to 7) | 1,000 made-up clients, and each param at both ends | Run a real book beside the desk's own numbers, and read every rejection's reason |
| **Records in SQL Server** (step 11) | Races between threads of one process over SQLite in WAL mode | Run `tests/api/test_adversarial_api.py` against a scratch database of the new kind |
| **Windows sign-in and roles** (step 10) | None: everyone is a guest, and the server listens on 127.0.0.1 only | Sign in from a domain machine, let the token run out with a page open, and try a user with no role |
| **Order routing** (step 12) | Paper orders, recorded and sent nowhere | Send one batch to the order system's test venue, resend it with the same `batch_id`, then cancel it |
| **Azure DevOps pipelines and packages** (step 1) | Checks run by hand. There is no pipeline file | Build both lock files from the internal feeds, on an agent with no internet |
| **AKS** | One process on one machine. There is no image or manifest | Run one replica with a disk of its own. A second replica needs step 11 first, and a restart loses the queue |
| **Citrix and Windows browsers** | Headless Chromium on Linux at 1440 × 900 and 1280 × 800 | Open the ladder's workspace in a session without a GPU, and time its first tab and a scroll of its blotter |
| **Many users at once** | One browser, and up to sixteen calls at a time | Watch the queue: one run is solved at a time, eight wait, and the next is refused with a 429 |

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
