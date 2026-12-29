from trellis.testing import ContractTests

from trellis_examples.models.muni_liquidity import model


class TestContract(ContractTests):
    model = model
