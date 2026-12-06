import pytest
from app.solon_budget import (
    benchmark_budget, benchmark_request_deadline, benchmark_work_limit,
    EXPLICIT_SOLON_MAX_SECONDS,
)


@pytest.mark.parametrize('mode,founder,enabled,expected', [
    ('ON', True, True, 70), ('OFF', True, True, 70),
    (None, True, True, 65), ('ON', False, True, 65),
    ('ON', True, False, 65), ('INVALID', True, True, 65),
])
def test_deadline(mode, founder, enabled, expected):
    assert benchmark_request_deadline(base=65, mode=mode, founder=founder, enabled=enabled) == expected


@pytest.mark.parametrize('eligible,online,expected', [
    (True, True, 64), (False, True, 56), (True, False, 56), (False, False, 56),
])
def test_explicit_work_limit(eligible, online, expected):
    assert benchmark_work_limit(base=56, deadline=70, eligible=eligible,
                                online=online, cap=EXPLICIT_SOLON_MAX_SECONDS) == expected


@pytest.mark.parametrize('elapsed,expected', [(29.361, 8), (32, 6), (38, 0), (50, 0)])
def test_explicit_budget(elapsed, expected):
    assert benchmark_budget(elapsed=elapsed, work_limit=64, generation=16,
                            entailment=10, cap=EXPLICIT_SOLON_MAX_SECONDS) == expected


def test_ordinary_unchanged():
    assert benchmark_work_limit(base=56, deadline=65, eligible=True, online=True) == 59
    assert benchmark_budget(elapsed=29.361, work_limit=59, generation=16, entailment=10) == 3


def test_never_consume_finalization():
    assert benchmark_work_limit(base=56, deadline=65, eligible=True, online=True,
                                cap=EXPLICIT_SOLON_MAX_SECONDS) == 59
