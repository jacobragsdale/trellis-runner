from trellis.testing import ContractTests

from trellis_examples.models.taxable_cash import model


class TestContract(ContractTests):
    model = model
