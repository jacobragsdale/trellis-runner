from trellis.testing import ContractTests

from trellis_examples.models.taxable_liquidation import model


class TestContract(ContractTests):
    model = model
