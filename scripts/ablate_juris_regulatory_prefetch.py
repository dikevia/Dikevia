"""Simulate scheduling with identical empty responses and connector delays."""
import asyncio
import json
import logging
import math
import statistics
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from app import orchestrator as o
from app.ai_provider import LegalResearchPlan
from app.schemas import AskRequest

logging.disable(logging.CRITICAL)


async def run(question, enabled):
    calls = Counter()
    start = time.perf_counter()
    timing = {}

    async def plan(**kwargs):
        calls["planner"] += 1
        return LegalResearchPlan(queries=[question, f"conditions territoriales {question[:150]}"], legal_issues=[])

    async def indexed(*args, **kwargs):
        calls["index"] += 1
        await asyncio.sleep(.008)
        return []

    async def loda(*args, **kwargs):
        calls["loda"] += 1
        await asyncio.sleep(.025)
        return []

    def official(name):
        async def search(*args, **kwargs):
            calls[name] += 1
            await asyncio.sleep(.004)
            return []
        return search

    async def token(self):
        calls["oauth"] += 1
        return "mock"

    def record(*args, **kwargs):
        timing.setdefault("first_pool", (time.perf_counter() - start) * 1000)
        return []

    with patch.object(o.settings, "juris_parallel_regulatory_prefetch_enabled", enabled), \
         patch.object(o.settings, "juris_corpus_crosscheck_enabled", True), \
         patch.object(o.settings, "cgfp_enabled", False), \
         patch.object(o.settings, "juris_legal_graph_enabled", False), \
         patch.object(o, "plan_legal_research", plan), \
         patch.object(o, "gemini_primary_in_cooldown", return_value=False), \
         patch.object(o, "search_legal_corpus", indexed), \
         patch.object(o, "select_multi_source_chunks", record), \
         patch.object(type(o.legifrance), "configured", property(lambda self: True)), \
         patch.object(type(o.legifrance), "_get_token", token), \
         patch.object(o.legifrance, "search_regulatory_texts", loda), \
         patch.object(o.legifrance, "search_code_articles", official("code")), \
         patch.object(o.case_law_connector, "search", official("cetat")):
        response = await o.LegalOrchestrator().ask(
            AskRequest(question=question, public_service="FPT"), "00000000-0000-0000-0000-000000000001",
            conn=object(),
        )
    return timing.get("first_pool"), calls, response.verification_status


async def main():
    for path in ("fpt_pilot_15_v1.json", "fpt_chatbot_eval_v1.json"):
        cases = json.loads((Path("docs/quality") / path).read_text())["cases"]
        results = {False: [], True: []}
        for index, case in enumerate(cases):
            for flag in ((False, True) if index % 2 == 0 else (True, False)):
                results[flag].append(await run(case["question"], flag))
        for flag, rows in results.items():
            durations = sorted(elapsed for elapsed, _, _ in rows if elapsed is not None)
            print(json.dumps({
                "dataset": path, "initial_prefetch": flag, "cases": len(cases),
                "cases_reaching_pool": len(durations), "zero_network_calls": True,
                "p50_ms": round(statistics.median(durations), 2),
                "p95_ms": round(durations[math.ceil(.95 * len(durations)) - 1], 2),
                "connector_calls": sum((row[1] for row in rows), Counter()),
                "statuses": Counter(row[2] for row in rows),
                "same_cases_same_calls": all(a[1:] == b[1:] for a,b in zip(results[False], results[True])),
            }))


if __name__ == "__main__":
    asyncio.run(main())
