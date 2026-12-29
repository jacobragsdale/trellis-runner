"""`benchmarks` and `benchmark_sectors`: the risk and the sector weights a portfolio is measured against."""

from trellis import Id, Row

from trellis_examples.datasets.fields import Dts, Name, Spread, Weight, Years, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.taxables import Sector


class Benchmark(Row):
    benchmark_id: Id
    benchmark_name: Name
    ytm: Yield
    oas: Spread
    effective_duration: Years
    krd_2y: Years
    krd_5y: Years
    krd_10y: Years
    krd_20y: Years
    krd_30y: Years
    dts: Dts


class BenchmarkSector(Row):
    benchmark_id: Id
    sector: Sector
    weight: Weight


BENCHMARKS = warehouse("benchmarks", Benchmark, key=("benchmark_id",))
BENCHMARK_SECTORS = warehouse("benchmark_sectors", BenchmarkSector, key=("benchmark_id", "sector"))
