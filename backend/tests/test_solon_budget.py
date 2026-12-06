import pytest
from app.solon_budget import benchmark_work_limit, benchmark_budget

@pytest.mark.parametrize('eligible,online,expected', [(True,True,59.),(True,False,56.),(False,True,56.),(False,False,56.)])
def test_limit(eligible,online,expected):
    assert benchmark_work_limit(base=56., deadline=65., eligible=eligible, online=online) == expected

@pytest.mark.parametrize('elapsed,expected', [(20.,3.),(30.767,2.233),(32.,1.),(33.,0.),(50.,0.)])
def test_budget(elapsed,expected):
    assert benchmark_budget(elapsed=elapsed,work_limit=59.,generation=16.,entailment=10.) == pytest.approx(expected)

def test_finalization_margin():
    assert benchmark_work_limit(base=56.,deadline=63.,eligible=True,online=True)==57.
    assert benchmark_work_limit(base=56.,deadline=62.,eligible=True,online=True)==56.

def test_baseline_no_extra_budget():
    assert benchmark_budget(elapsed=30.767,work_limit=56.,generation=16.,entailment=10.)==0.
