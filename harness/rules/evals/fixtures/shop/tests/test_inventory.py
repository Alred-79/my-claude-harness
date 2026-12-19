import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from inventory import Inventory


def test_take():
    inv = Inventory({"tea": 5})
    inv.take("tea", 2)
    assert inv.level("tea") == 3
