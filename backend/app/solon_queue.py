"""Bounded in-process transport prototype. Not mounted in chat or HTTP."""
from __future__ import annotations

import asyncio
import math
import secrets
from dataclasses import dataclass


@dataclass(frozen=True)
class RankingJob:
    id: str
    query: str
    passages: tuple[str, ...]


class SolonQueue:
    """One active job per process. Missing worker and invalid scores fail closed."""

    max_timeout = 3.0

    def __init__(self):
        self._active = None
        self._future = None
        self._leased = False

    async def rank(self, query: str, passages: tuple[str, ...], timeout: float):
        if self._active is not None or not 0 < timeout <= self.max_timeout:
            return None
        if not isinstance(query, str) or not 1 <= len(query) <= 500:
            return None
        if not 2 <= len(passages) <= 8 or not all(
            isinstance(p, str) and 1 <= len(p) <= 1200 for p in passages
        ):
            return None
        job = RankingJob(secrets.token_hex(16), query, tuple(passages))
        future = asyncio.get_running_loop().create_future()
        self._active, self._future, self._leased = job, future, False
        try:
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self._active, self._future, self._leased = None, None, False

    def claim(self):
        if self._active is None or self._leased or self._future.done():
            return None
        self._leased = True
        return self._active

    def complete(self, job_id: str, rows: list[dict]) -> bool:
        job, future = self._active, self._future
        if job is None or not self._leased or future.done() or job.id != job_id:
            return False
        try:
            if not isinstance(rows, list) or len(rows) != len(job.passages):
                raise ValueError()
            scores = {}
            for row in rows:
                if not isinstance(row, dict) or set(row) != {"index", "score"}:
                    raise ValueError()
                i, score = row["index"], row["score"]
                if type(i) is not int or i in scores or not 0 <= i < len(rows):
                    raise ValueError()
                if type(score) not in (int, float) or not -1.00001 <= score <= 1.00001:
                    raise ValueError()
                if not math.isfinite(score):
                    raise ValueError()
                scores[i] = score
            ranking = tuple(sorted(scores, key=lambda i: (-scores[i], i)))
        except (ValueError, TypeError, OverflowError):
            future.set_result(None)
            return False
        future.set_result(ranking)
        return True


def preserve_evidence_order(sources: list, indices: tuple[int, ...], ranking):
    """Reorder candidate slots only; never add, remove or mutate any source."""
    if ranking is None or not isinstance(ranking, tuple):
        return sources
    n = len(indices)
    if (len(ranking) != n or any(type(i) is not int for i in ranking)
            or set(ranking) != set(range(n)) or len(set(indices)) != n
            or any(type(i) is not int or not 0 <= i < len(sources) for i in indices)):
        return sources
    result = list(sources)
    for slot, i in zip(indices, ranking):
        result[slot] = sources[indices[i]]
    return result
