from trellis.testing import ContractTests

from trellis_examples.models.taxable_rebalance import model


class TestContract(ContractTests):
    model = model
