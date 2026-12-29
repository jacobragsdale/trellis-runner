"""Credit ratings, the NAIC's twenty designation categories, and the life RBC C-1 charge of each."""

from typing import Literal, cast

from trellis_examples.rows import choices

type Rating = Literal["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-", "CCC+", "CCC", "CCC-", "D"]
type Naic = Literal["1.A", "1.B", "1.C", "1.D", "1.E", "1.F", "1.G", "2.A", "2.B", "2.C", "3.A", "3.B", "3.C", "4.A", "4.B", "4.C", "5.A", "5.B", "5.C", "6"]
type ReserveRule = Literal["designation", "category_2028"]

RATINGS = cast("tuple[Rating, ...]", choices(Rating))
"""Best first. A rating's place here is its score: AAA is 0, and BBB- is 9."""
NAIC = cast("tuple[Naic, ...]", choices(Naic))
SCORE: dict[str, int] = {rating: score for score, rating in enumerate(RATINGS)}
NAIC_OF: dict[str, Naic] = dict(zip(RATINGS, NAIC, strict=True))
NAIC_SCORE: dict[str, int] = {naic: score for score, naic in enumerate(NAIC)}
LOWEST_IG = SCORE["BBB-"]

C1_FACTOR: dict[str, float] = {
    "1.A": 0.00158,
    "1.B": 0.00271,
    "1.C": 0.00419,
    "1.D": 0.00523,
    "1.E": 0.00657,
    "1.F": 0.00816,
    "1.G": 0.01016,
    "2.A": 0.01261,
    "2.B": 0.01523,
    "2.C": 0.02168,
    "3.A": 0.03151,
    "3.B": 0.04537,
    "3.C": 0.06017,
    "4.A": 0.07386,
    "4.B": 0.09535,
    "4.C": 0.12428,
    "5.A": 0.16942,
    "5.B": 0.23798,
    "5.C": 0.30000,
    "6": 0.30000,
}
"""The pre-tax C-1 charge per dollar of book value, by designation category: NAIC life RBC proposal 2021-11-L, whose
factors have applied since year-end 2021. Bonds the US government backs in full carry no charge; their rows say 0."""


def naic_bucket(naic: str) -> int:
    """The designation, 1 to 6, of a category such as `2.B`."""
    return int(naic[0])


def goes_to_avr(gain: float, bought: str, sold: str, rule: ReserveRule = "designation") -> bool:
    """Whether a bond's whole realized gain or loss is credit-related, and so goes to the AVR rather than the IMR.

    `designation` is the rule in force: a move of more than one of the six designations between purchase and sale, such
    as 1 to 3. `category_2028` is SSAP No. 7 as adopted in November 2026 for years from 2028: only a loss can go to the
    AVR, and does after a fall of more than three of the twenty categories that does not end in NAIC 1."""
    if rule == "designation":
        return abs(naic_bucket(sold) - naic_bucket(bought)) > 1
    return gain < 0 and naic_bucket(sold) > 1 and NAIC_SCORE[sold] - NAIC_SCORE[bought] > 3
