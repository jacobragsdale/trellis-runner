from trellis.testing import ContractTests

from trellis_examples.models.muni_ladder import model


class TestContract(ContractTests):
    model = model
