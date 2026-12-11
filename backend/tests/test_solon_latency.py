import pytest
from app.solon_budget import (
    benchmark_budget, benchmark_request_deadline, benchmark_work_limit,
    EXPLICIT_SOLON_MAX_SECONDS, benchmark_synthesis_work_limit,
)


@pytest.mark.parametrize('mode,founder,enabled,expected', [
    ('ON', True, True, 120), ('OFF', True, True, 120),
    ('GEMMA', True, True, 120), ('COMBINED', True, True, 120),
    (None, True, True, 65), ('ON', False, True, 65),
    ('ON', True, False, 65), ('INVALID', True, True, 65),
])
def test_deadline(mode, founder, enabled, expected):
    assert benchmark_request_deadline(base=65, mode=mode, founder=founder, enabled=enabled) == expected


@pytest.mark.parametrize('eligible,online,expected', [
    (True, True, 76), (False, True, 56), (True, False, 56), (False, False, 56),
])
def test_explicit_work_limit(eligible, online, expected):
    assert benchmark_work_limit(base=56, deadline=120, eligible=eligible,
                                online=online, cap=EXPLICIT_SOLON_MAX_SECONDS) == expected


@pytest.mark.parametrize('elapsed,expected', [(43.124, 20), (68, 20), (80, 8), (88, 0)])
def test_explicit_budget(elapsed, expected):
    assert benchmark_budget(elapsed=elapsed, work_limit=114, generation=16,
                            entailment=10, cap=EXPLICIT_SOLON_MAX_SECONDS) == expected


def test_ordinary_unchanged():
    assert benchmark_work_limit(base=56, deadline=65, eligible=True, online=True) == 59
    assert benchmark_budget(elapsed=29.361, work_limit=59, generation=16, entailment=10) == 3


def test_never_consume_finalization():
    assert benchmark_work_limit(base=56, deadline=65, eligible=True, online=True,
                                cap=EXPLICIT_SOLON_MAX_SECONDS) == 59


@pytest.mark.parametrize("mode", ["ON", "OFF", "GEMMA", "COMBINED"])
def test_extended_synthesis_only_for_authorized_experiment(mode):
    assert benchmark_synthesis_work_limit(base=56, deadline=120, mode=mode,
                                          founder=True, enabled=True) == 114
    assert benchmark_synthesis_work_limit(base=56, deadline=120, mode=mode,
                                          founder=False, enabled=True) == 56
    assert benchmark_synthesis_work_limit(base=56, deadline=120, mode=mode,
                                          founder=True, enabled=False) == 56

def test_classic_synthesis_budget_unchanged():
    assert benchmark_synthesis_work_limit(base=56, deadline=65, mode=None,
                                          founder=True, enabled=True) == 56


@pytest.mark.parametrize("mode", [None, "AUTO", "ON", "OFF", "GEMMA", "COMBINED", "INVALID"])
@pytest.mark.parametrize("gemma_enabled,solon_enabled", [(False, False), (False, True), (True, False), (True, True)])
def test_shared_benchmark_switch_policy(mode, gemma_enabled, solon_enabled):
    from app.solon_budget import benchmark_mode_enabled

    expected = gemma_enabled if mode == "GEMMA" else (
        gemma_enabled and solon_enabled if mode == "COMBINED" else solon_enabled
    )
    assert benchmark_mode_enabled(mode, gemma_enabled=gemma_enabled, solon_enabled=solon_enabled) == expected
