from trellis.testing import ContractTests

from trellis_studio.models.taxable_liquidation import model


class TestContract(ContractTests):
    model = model
