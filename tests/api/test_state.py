"""The institutional allocator's plan and shared inventory, as the API rebuilds them."""

from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from api_client import Api
from helpers import frames

type RunOf = Callable[..., dict[str, Any]]
MODEL = "inst_allocator"


def test_the_plan_is_read_in_waves(run_of: RunOf) -> None:
    run = run_of(MODEL)
    waves = run["plan"]["waves"]
    assert len(waves) > 1, "the default params no longer make waves"
    solved = [portfolio for wave in waves for step in wave for portfolio in step["portfolio_ids"]]
    assert len(solved) == len(set(solved)) == run["portfolio_count"]
    assert "series" in run["plan"]["tree"]


def test_inventory_runs_down_from_wave_to_wave(api: Api, run_of: RunOf) -> None:
    run = run_of(MODEL)
    bought: dict[str, Counter[str]] = defaultdict(Counter)
    for item in api.proposals(run["id"], side="Buy"):
        bought[item["portfolio_id"]][item["bond_id"]] += item["face_usd"]
    taken: Counter[str] = Counter()
    decided: list[str] = []
    for number, wave in enumerate(run["plan"]["waves"], 1):
        for step in wave:
            for portfolio in step["portfolio_ids"]:
                before = api.get(f"/runs/{run['id']}/state-before/{portfolio}")
                assert before["wave"] == number
                assert before["group_id"] == step["group_id"]
                assert set(before["decided_before"]) == set(decided)
                assert before["resources"], "the inventory has no names"
                for offer in before["resources"]:
                    assert offer["at_start"] - offer["left"] == taken[offer["id"]], f"{offer['id']} before {portfolio}"
        for step in wave:
            decided += step["portfolio_ids"]
            for portfolio in step["portfolio_ids"]:
                taken += bought[portfolio]
    assert taken, "nothing was bought, so nothing ran down"


def test_the_state_s_own_fields_come_too(api: Api, run_of: RunOf) -> None:
    run = run_of(MODEL)
    first, last = (api.get(f"/runs/{run['id']}/state-before/{wave[0]['portfolio_ids'][0]}") for wave in (run["plan"]["waves"][0], run["plan"]["waves"][-1]))
    assert first["state"] != last["state"]
    assert first["decided_before"] == []
    assert all(resource["left"] == resource["at_start"] for resource in first["resources"])


def test_state_is_refused_where_there_is_none(api: Api, run_of: RunOf) -> None:
    stateless = run_of("muni_tlh")
    client = str(frames("muni_tlh")["portfolios"]["portfolio_id"].iloc[0])
    assert "no state" in api.get(f"/runs/{stateless['id']}/state-before/{client}", 400)["detail"]
    api.get(f"/runs/{run_of(MODEL)['id']}/state-before/NOPE", 404)
