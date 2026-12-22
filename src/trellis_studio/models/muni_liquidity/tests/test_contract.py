from trellis.testing import ContractTests

from trellis_studio.models.muni_liquidity import model


class TestContract(ContractTests):
    model = model
