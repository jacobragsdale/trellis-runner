from trellis.testing import ContractTests

from trellis_studio.models.taxable_rebalance import model


class TestContract(ContractTests):
    model = model
