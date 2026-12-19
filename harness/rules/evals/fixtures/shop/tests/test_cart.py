import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from cart import Cart


def test_total():
    c = Cart()
    c.add("tea", 3.5, 2)
    c.add("cake", 4.0)
    assert c.total() == 11.0
