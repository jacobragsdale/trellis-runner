from trellis.testing import ContractTests

from trellis_examples.models.inst_allocator import model


class TestContract(ContractTests):
    model = model
