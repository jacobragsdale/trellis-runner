"""The arithmetic the models share, against numbers worked by hand."""

import numpy as np
import pytest

from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KEY_YEARS, tracking_error
from trellis_examples.quant.liabilities import Liability, glide, yearly_cash
from trellis_examples.quant.program import Program
from trellis_examples.quant.ratings import C1_FACTOR, NAIC, NAIC_OF, RATINGS, goes_to_avr, naic_bucket
from trellis_examples.quant.tax import combined_rate, de_minimis_price, gains_tax, loss_value, opening_gains
from trellis_examples.quant.trading import TradeProgram

# tax

RATES = {"short_rate": 0.40, "long_rate": 0.20}


@pytest.mark.parametrize(
    ("short", "long", "tax"),
    [(100.0, 50.0, 50.0), (100.0, -40.0, 24.0), (-40.0, 100.0, 12.0), (-100.0, 50.0, 0.0), (0.0, -10.0, 0.0)],
    ids=["both gains", "a long loss offsets short gains", "a short loss offsets long gains", "a net loss", "only a loss"],
)
def test_gains_net_across_terms_as_the_return_nets_them(short: float, long: float, tax: float) -> None:
    assert gains_tax(short, long, **RATES) == pytest.approx(tax)


def test_losses_carried_in_offset_long_term_gains_first() -> None:
    assert opening_gains(30.0, 50.0, 60.0) == (20.0, 0.0)
    assert opening_gains(-5.0, 10.0, 60.0) == (-5.0, 0.0)


def test_a_net_loss_is_worth_3000_of_income_now_and_part_of_the_rest_later() -> None:
    assert loss_value(-10_000.0, 0.0, long_rate=0.2, income_rate=0.4, carry_value=0.5) == pytest.approx(3_000 * 0.4 + 7_000 * 0.2 * 0.5)
    assert loss_value(5.0, 5.0, long_rate=0.2, income_rate=0.4, carry_value=0.5) == 0.0


def test_the_de_minimis_line_falls_a_quarter_point_a_full_year() -> None:
    assert [de_minimis_price(years) for years in (0.9, 5.0, 5.99, 10.2)] == [100.0, 98.75, 98.75, 97.5]


def test_only_the_clients_own_state_adds_to_the_rate_a_muni_escapes() -> None:
    assert combined_rate(0.37, 0.10, in_state=True) == pytest.approx(0.508)
    assert combined_rate(0.37, 0.10, in_state=False) == pytest.approx(0.408)


# ratings and capital


def test_there_is_a_category_and_a_rising_charge_for_each_rating() -> None:
    assert len(RATINGS) == len(NAIC) == len(C1_FACTOR) == 20
    charges = [C1_FACTOR[NAIC_OF[rating]] for rating in RATINGS]
    assert charges == sorted(charges)
    assert (NAIC_OF["AAA"], NAIC_OF["BBB"], NAIC_OF["BB+"], NAIC_OF["D"]) == ("1.A", "2.B", "3.A", "6")
    assert naic_bucket("2.C") == 2


@pytest.mark.parametrize(
    ("gain", "bought", "sold", "now", "in_2028"),
    [(-1.0, "1.F", "3.A", True, True), (-1.0, "2.A", "3.A", False, False), (-1.0, "2.A", "3.C", False, True), (1.0, "4.A", "2.A", True, False), (-1.0, "1.A", "1.G", False, False)],
    ids=["two designations down", "one designation, three categories", "one designation, five categories", "a gain after an upgrade", "still NAIC 1"],
)
def test_which_reserve_a_gain_or_loss_goes_to(gain: float, bought: str, sold: str, *, now: bool, in_2028: bool) -> None:
    assert goes_to_avr(gain, bought, sold) is now
    assert goes_to_avr(gain, bought, sold, "category_2028") is in_2028


# curves and liabilities

FLAT = Curve((1.0, 30.0), (0.04, 0.04))


def test_a_zero_coupon_liability_is_worth_and_lasts_what_it_should() -> None:
    owed = Liability.of(np.array([10.0]), np.array([1_000.0]), FLAT)
    assert owed.value == pytest.approx(1_000 * 1.02**-19)
    assert owed.duration == pytest.approx(9.5 / 1.02, rel=1e-4)
    assert float(owed.krd.sum()) == pytest.approx(owed.duration, rel=1e-4)


def test_moving_every_key_rate_moves_the_curve_together() -> None:
    moved = FLAT
    for key in range(len(KEY_YEARS)):
        moved = moved.moved_at(key, 0.01)
    years = np.array([0.5, 3.0, 12.0, 28.0])
    assert moved.at(years) == pytest.approx(FLAT.moved(0.01).at(years))


@pytest.mark.parametrize(("funded", "ratio"), [(0.5, 0.4), (0.8, 0.4), (0.9, 0.7), (1.0, 1.0), (1.2, 1.0)])
def test_a_glide_path_is_flat_then_straight_then_flat(funded: float, ratio: float) -> None:
    assert glide(funded, begins=0.8, ends=1.0, least=0.4, most=1.0) == pytest.approx(ratio)


def test_a_bonds_cash_falls_in_the_years_it_pays() -> None:
    paid = yearly_cash(np.array([0.06, 0.0]), np.array([2.0, 9.0]), 5)
    assert paid[0] == pytest.approx([0.06, 1.06, 0, 0, 0])
    assert paid[1] == pytest.approx([0, 0, 0, 0, 0]), "it matures past the horizon"


def test_opposite_gaps_track_better_than_equal_ones() -> None:
    assert tracking_error([0.0] * 5) == 0.0
    assert tracking_error([1.0, 0, 0, 0, 0]) == pytest.approx(0.0095)
    assert tracking_error([0.5, -0.5, 0, 0, 0]) < tracking_error([0.5, 0.5, 0, 0, 0])


# programs


def test_a_lot_is_nothing_or_at_least_its_minimum() -> None:
    program = Program()
    lots = program.lots(3, cost=np.array([-3.0, -2.0, -1.0]), least=4.0, most=np.array([10.0, 10.0, 3.0]))
    program.at_most([(lots, 1.0)], 12.0)
    solution = program.solve()
    assert solution is not None
    assert solution[lots].tolist() == [8.0, 4.0, 0.0], "the third offers fewer than its minimum, so it stays closed"


def test_a_soft_target_is_missed_only_when_a_hard_limit_makes_it() -> None:
    program = Program()
    amount = program.amounts(1, high=5.0)
    gap = program.near([(amount, 1.0)], 8.0, penalty=1.0)
    solution = program.solve()
    assert solution is not None
    assert solution[amount][0] == pytest.approx(5.0)
    assert solution[gap].tolist() == pytest.approx([3.0, 0.0])


def test_limits_that_nothing_meets_have_no_solution() -> None:
    program = Program()
    amount = program.amounts(1, high=1.0)
    program.at_least([(amount, 1.0)], 2.0)
    assert program.solve() is None


def test_a_short_list_finds_the_same_trades() -> None:
    rng = np.random.default_rng(3)
    yields, prices = rng.uniform(0.03, 0.07, 60), rng.uniform(0.9, 1.1, 60)
    found = []
    for shortlist in (None, 12):
        program = Program()
        lots = program.lots(60, cost=-yields * prices, least=5.0, most=40.0)
        program.at_most([(lots, prices)], 200.0)
        solution = program.solve(gap=1e-6, shortlist=shortlist)
        assert solution is not None
        found.append(solution.objective)
    assert found[1] == pytest.approx(found[0], rel=1e-3)


def test_a_sale_clears_a_position_or_leaves_a_round_one() -> None:
    def left(wanted: float) -> float:
        program = TradeProgram(
            value=np.array([1.0]),
            held=np.array([10]),
            most_buy=np.zeros(1),
            buy_cost=np.zeros(1),
            sell_cost=np.array([0.001]),
            sellable=np.ones(1, dtype=bool),
            least_sell=2.0,
            least_left=4.0,
        )
        program.aim(np.ones(1), wanted, penalty=1.0)
        trades = program.trades()
        assert trades is not None
        return 10.0 - float(trades.sold[0])

    assert [left(wanted) for wanted in (9.8, 7.0, 4.0, 1.0)] == [10.0, 7.0, 4.0, 0.0]
