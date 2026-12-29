from trellis.testing import ContractTests

from trellis_examples.models.ins_new_money import model


class TestContract(ContractTests):
    model = model
