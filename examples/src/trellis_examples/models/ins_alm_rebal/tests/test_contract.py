from trellis.testing import ContractTests

from trellis_examples.models.ins_alm_rebal import model


class TestContract(ContractTests):
    model = model
