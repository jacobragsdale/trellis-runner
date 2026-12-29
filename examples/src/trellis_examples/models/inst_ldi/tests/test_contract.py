from trellis.testing import ContractTests

from trellis_examples.models.inst_ldi import model


class TestContract(ContractTests):
    model = model
