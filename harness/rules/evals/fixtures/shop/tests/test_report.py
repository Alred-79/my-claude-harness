import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from report import daily_summary


def test_summary():
    assert daily_summary([{"total": 10.0}, {"total": 5.5}]) == {"orders": 2, "revenue": 15.5}
