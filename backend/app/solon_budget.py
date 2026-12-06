"""Bound the experimental worker without reducing answer or validation reserves."""

SOLON_MAX_SECONDS = 3.0
FINALIZATION_MIN_SECONDS = 6.0


def benchmark_work_limit(*, base, deadline, eligible, online):
    if not eligible or not online:
        return base
    return base + min(SOLON_MAX_SECONDS, max(0.0, deadline - base - FINALIZATION_MIN_SECONDS))


def benchmark_budget(*, elapsed, work_limit, generation, entailment):
    return min(SOLON_MAX_SECONDS, max(0.0, work_limit - elapsed - generation - entailment))
