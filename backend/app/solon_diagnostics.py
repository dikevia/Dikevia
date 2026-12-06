"""Standalone prototype: bounded, content-free Solon diagnostics."""
import logging
from enum import Enum

class Reason(Enum):
    DISABLED = 'DISABLED'
    NOT_ENTITLED = 'NOT_ENTITLED'
    NOT_ISOLATED = 'NOT_ISOLATED'
    NO_BUDGET = 'NO_BUDGET'
    QUESTION_NOT_ALLOWED = 'QUESTION_NOT_ALLOWED'
    WORKER_OFFLINE = 'WORKER_OFFLINE'
    INSUFFICIENT_CANDIDATES = 'INSUFFICIENT_CANDIDATES'
    RANKING_UNAVAILABLE = 'RANKING_UNAVAILABLE'
    RANKING_ACCEPTED = 'RANKING_ACCEPTED'
    ADAPTER_ERROR = 'ADAPTER_ERROR'

def gate(*, enabled, founder, isolated, budget_seconds, allowed_question, online, max_timeout=3.0):
    for ok, reason in ((enabled, Reason.DISABLED), (founder, Reason.NOT_ENTITLED),
                       (isolated, Reason.NOT_ISOLATED), (0 < budget_seconds <= max_timeout, Reason.NO_BUDGET),
                       (allowed_question, Reason.QUESTION_NOT_ALLOWED), (online, Reason.WORKER_OFFLINE)):
        if not ok:
            return reason
    return None

def emit(reason, *, candidates=0, elapsed_ms=0):
    if not isinstance(reason, Reason):
        raise ValueError('Unknown diagnostic reason')
    if type(candidates) is not int or not 0 <= candidates <= 8:
        raise ValueError('Invalid candidate count')
    if type(elapsed_ms) is not int or not 0 <= elapsed_ms <= 3600000:
        raise ValueError('Invalid duration')
    logging.getLogger('juris.solon').warning('JURIS_SOLON_BENCHMARK reason=%s candidates=%d elapsed_ms=%d', reason.value, candidates, elapsed_ms)
