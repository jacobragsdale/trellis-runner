# Release checks

A release check answers one question: is this new version of a model ready to replace the live one?
It solves days you have already run on the new version, shows only what came out differently, and records
who decided and why. You still give the verdict. The page does the repeating and the comparing.

![The top of a check: the verdict, the counts, both versions and the checklist](images/release-check.png)

*Every picture here is the demo. Its insurers, bonds and prices are made up.*

## Review a candidate

1. Open **Release checks** and start one. Pick the model, the candidate version, the saved runs and the reviewer.
2. Read the top. It says **Ready**, **Needs review** or **Not ready**, and lists what stands in the way.
   Leadership can stop here.
3. Read the checklist. The page measures some checks. Others wait for your answer and a note.
4. Open each difference. Live and candidate sit side by side, with the reasons, the metrics and the trades.
   Mark it **expected** or **a problem** and say why. Mark several at once if one reason covers them.
5. Try it yourself. Pick a saved day and a portfolio, change a parameter and run it on the candidate.
6. Sign off. The button stays shut while a check fails or anything is unreviewed. After you sign, the record
   cannot change. Print it, or download it as JSON.

![One portfolio that live accepted and the candidate rejects](images/release-check-difference.png)

A changed result is not a failed one. A release changes results on purpose, so a change only waits for someone to
look at it. **Failed to solve** means the candidate's code stopped, and nobody can mark that away.

### See it with made-up data

Run `python3 ui/e2e/serve.py 8821` after the [setup](../README.md#setup), and open
<http://127.0.0.1:8821/release-checks>. Two candidates are waiting. Both make large inflows buy fewer, larger pieces.

- `1.5.0-rc1` also has a deliberate fault. It rejects one insurer on two days, so it cannot be signed.
- `1.5.0-rc2` has the fault removed. Of 25 results, 18 match and 7 changed as intended. Review it and sign it.

![The signed record](images/release-check-record.png)

## How it works

The check runs as one Job on the candidate's image. It replays each saved run on the inputs that run saved, then
compares the two results with the functions behind `trellis diff`. It uses those and not `trellis regress`, because
`regress` skips runs loaded from fixtures, as every demo run is. A trial is the same kind of Job for one portfolio.

The checks and tolerances are data in the model's own folder, in `release_checks.json`
([example](../examples/src/trellis_examples/models/ins_new_money/release_checks.json)).

| Kind | What it measures |
| --- | --- |
| `faults` | Results the candidate could not solve |
| `newly_rejected` | Portfolios live accepted and the candidate rejects |
| `changed_share` | The share of results that differ |
| `metric_change` | The largest move of one metric, where both versions accept |
| `question` | Nothing. A person answers it |

Each measured check has a limit, `at_most`. Over it, the check fails, or asks a person if it says `"over": "person"`.
The live version's file is the one that counts, so a candidate cannot loosen its own checks. The page says when the
candidate's file differs. A model with no live file uses the candidate's.

**Who can see it.** Two people: whoever started the check, on their own saved runs, and the one reviewer they named.
Only the reviewer can answer, mark and sign. Reviewers come from a list the service is set up with. Being named does
not open the runs behind the check. Everyone else is told the check does not exist. One person can hold both roles,
and the record names both.

**What the record holds.** Who signed and when, both versions with their image digests, the saved runs and their
snapshots, the checklist, the tolerances and every note. The database refuses to change or delete it, and its SHA-256
digest shows if a copy was altered. A database administrator could still remove that protection. If you need more,
keep copies elsewhere. Signing deploys nothing.

## What it proves

It proves how the candidate behaves on the days you chose, with the inputs saved on those days. It does not prove:

- **Live data feeds.** Replays never call them. Test a feed change separately.
- **Days you did not choose.** Include a hard day, such as a large inflow or a thin market.
- **That the candidate reports honestly.** Its own image makes the comparison. The server only checks that the
  report covers every run, portfolio and check. That catches mistakes, and not a deliberate lie.
- **Group effects in a trial.** A trial solves one portfolio alone, and some models share supply between portfolios.

In the local demo there is no image, so the digest is of the model's source.

**Comparing with an older system.** The check compares two versions of a Trellis model. To compare with a system
that is not on Trellis, first convert its old inputs and results into Trellis snapshots with the same tables, keys and
units. This repository does not do that.

## Port it

1. Build the candidate as its own image, and export its catalogue with a new version and the image digest:
   `python -m trellis_worker --export catalog.json --version 1.5.0-rc1 --image registry/model@sha256:...`
2. Set `RUNNER_CANDIDATES` to the candidate catalogues' paths, separated by commas. Nobody can start an ordinary run
   on a candidate.
3. Set `RUNNER_REVIEWERS` to the users who may review. With users set and this empty, no check can start.
   Replace it with a group from your identity provider.
4. Write `release_checks.json` for each model with the person who tests it today. Start from the list they use.
5. Check that your fork's replay and comparison functions match the ones
   [the worker](../worker/src/trellis_worker/results/releasing.py) calls.
6. Run `python3 tests/release_checks.py`. It proves who can see a check, what blocks a signature and that a record
   stays locked. Then repeat the access tests with your real sign-in.

Keep the saved runs, both images and the database for as long as you must keep the record.
[Adapting the runner](porting.md) covers the rest.
