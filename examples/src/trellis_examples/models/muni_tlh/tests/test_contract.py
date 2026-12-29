from trellis.testing import ContractTests

from trellis_examples.models.muni_tlh import model


class TestContract(ContractTests):
    model = model
