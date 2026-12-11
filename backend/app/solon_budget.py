"""Bound the experimental worker without reducing answer or validation reserves."""

SOLON_MAX_SECONDS = 3.0
EXPLICIT_SOLON_MAX_SECONDS = 20.0
FINALIZATION_MIN_SECONDS = 6.0
EXPLICIT_DEADLINE_EXTRA_SECONDS = 55.0


def benchmark_request_deadline(*, base, mode, founder, enabled):
    if enabled and founder and mode in ("ON", "OFF", "GEMMA", "COMBINED"):
        return base + EXPLICIT_DEADLINE_EXTRA_SECONDS
    return base


def benchmark_work_limit(*, base, deadline, eligible, online, cap=SOLON_MAX_SECONDS):
    if not eligible or not online:
        return base
    return base + min(cap, max(0.0, deadline - base - FINALIZATION_MIN_SECONDS))


def benchmark_budget(*, elapsed, work_limit, generation, entailment, cap=SOLON_MAX_SECONDS):
    return min(cap, max(0.0, work_limit - elapsed - generation - entailment))


def benchmark_synthesis_work_limit(*, base, deadline, mode, founder, enabled):
    """Use the longer deadline only for explicitly authorized benchmark synthesis."""
    if founder and enabled and mode in ("ON", "OFF", "GEMMA", "COMBINED"):
        return max(base, deadline - FINALIZATION_MIN_SECONDS)
    return base


def benchmark_mode_enabled(mode, *, gemma_enabled, solon_enabled):
    """One switch policy for both the overall deadline and synthesis reserve."""
    if mode == "GEMMA":
        return gemma_enabled
    if mode == "COMBINED":
        return solon_enabled and gemma_enabled
    return solon_enabled
