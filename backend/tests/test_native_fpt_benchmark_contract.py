"""Native Android benchmark uses the real FPT fixture and stays opt-in."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "android" / "app"
JAVA = APP / "src" / "main" / "java" / "fr" / "dikevia" / "commercial"


def test_native_benchmark_can_start_a_new_campaign_after_100_answers():
    screen = (JAVA / "feature" / "home" / "NativeHomeScreen.kt").read_text(encoding="utf-8")
    activity = (JAVA / "NativePreviewActivity.kt").read_text(encoding="utf-8")
    assert '"Sans Solon · 100 questions"' in screen
    assert '"Reprendre le benchmark"' in screen
    assert 'benchmarkStore.createCampaign(userId, organizationId, mode, pairId)' in activity
    assert "benchmarkStore.compare(userId, organizationId," in activity


def test_native_benchmark_bundles_exact_100_canonical_questions():
    source = json.loads(
        (ROOT / "docs" / "quality" / "fpt_chatbot_eval_v1.json").read_text(
            encoding="utf-8"
        )
    )
    native = json.loads(
        (APP / "src" / "main" / "assets" / "fpt_questions_100.json").read_text(
            encoding="utf-8"
        )
    )
    assert native["benchmark"] == "FPT_Juridique_100_Questions"
    assert native["schema_version"] == "1.0"
    assert len(source["cases"]) == len(native["cases"]) == 100
    assert native["cases"] == [
        {"id": case["id"], "question": case["question"]}
        for case in source["cases"]
    ]


def test_native_founder_benchmark_never_uses_unverified_or_billed_identity():
    client = (JAVA / "core" / "api" / "DikeviaApiClient.kt").read_text(
        encoding="utf-8"
    )
    assert '"/api/v1/billing/subscription"' in client
    assert '"/api/v1/account/identity"' in client
    assert 'billing.optBoolean("founder_entitlement", false)' in client
    assert 'billing.optBoolean("billing_enabled", true)' in client
    assert 'identity.optBoolean("oidc_identity_verified", false)' in client
    assert '"/api/v1/chat/ask"' in client
    assert '"confirm_local_document_ai_transfer", false' in client


def test_native_benchmark_is_opt_in_resumable_and_never_invents_accuracy():
    activity = (JAVA / "NativePreviewActivity.kt").read_text(encoding="utf-8")
    store = (JAVA / "core" / "benchmark" / "NativeFptBenchmark.kt").read_text(
        encoding="utf-8"
    )
    screen = (JAVA / "feature" / "home" / "NativeHomeScreen.kt").read_text(
        encoding="utf-8"
    )
    assert "private fun startBenchmark(resumeCampaignId: String? = null)" in activity
    assert "private fun stopBenchmark()" in activity
    assert "private fun exportBenchmark(campaignId: String)" in activity
    assert "benchmarkStore.readAnswers" in activity
    assert "benchmarkStore.record" in activity
    assert "onStartBenchmark = { startBenchmark() }" in activity
    assert "benchmarkProgress.available" in screen
    assert "onStartBenchmark" in screen
    assert 'report.toString(2).toByteArray' in store
    assert 'put("reliability_percent", JSONObject.NULL)' in store
    assert 'put("legal_validation", "HUMAN_REVIEW_NOT_PERFORMED")' in store
    assert 'this(context.filesDir,' in store
    assert "accessToken" not in store
    assert "idToken" not in store


def test_native_benchmark_founder_menu_is_visible_even_without_optional_billing_flag():
    client = (JAVA / "core" / "api" / "DikeviaApiClient.kt").read_text(
        encoding="utf-8"
    )
    screen = (JAVA / "feature" / "home" / "NativeHomeScreen.kt").read_text(
        encoding="utf-8"
    )
    assert 'billing.has("billing_enabled")' in client
    assert 'billing.optBoolean("founder_entitlement", false)' in client
    assert "showBenchmark = authenticated," in screen
    assert "campaign.metrics.responses < benchmarkDataset.total" in screen
    assert "benchmarkProgress.available &&" in screen
    assert "Accès fondateur non confirmé" in screen


def test_native_benchmark_sends_same_embedding_as_normal_chat_and_exports_mode():
    activity = (JAVA / "NativePreviewActivity.kt").read_text(encoding="utf-8")
    client = (JAVA / "core" / "api" / "DikeviaApiClient.kt").read_text(
        encoding="utf-8"
    )
    store = (JAVA / "core" / "benchmark" / "NativeFptBenchmark.kt").read_text(
        encoding="utf-8"
    )
    # Both native paths use the same local encoder, without a remote AI call.
    assert "queryEmbeddingRuntime?.embedBlocking(question.trim())" in activity
    runtime = (JAVA / "core" / "api" / "NativeQueryEmbeddingRuntime.kt").read_text(encoding="utf-8")
    assert "benchmarkRuntime.embedWithDiagnostics(case.question)" in activity
    assert "embedWithDiagnostics(text).vector" in runtime
    assert '"embedding_diagnostics"' in activity and '"embedding_diagnostics"' in store
    assert "case.question, queryEmbedding = benchmarkEmbedding" in activity
    benchmark_method = client.split("fun askBenchmark(", 1)[1].split("fun ask(", 1)[0]
    normal_method = client.split("fun ask(", 1)[1]
    contract = (
        'require(queryEmbedding.size == 384 && queryEmbedding.all { it.isFinite() })',
        'payload.put("query_embedding_model", "Xenova/paraphrase-multilingual-MiniLM-L12-v2")',
        'payload.put("query_embedding", JSONArray().apply {',
    )
    for statement in contract:
        assert statement in benchmark_method
        assert statement in normal_method
    campaign = activity.split("val probe = benchmarkRuntime.benchmarkPreflight()", 1)[1]
    assert campaign.index("probe.vector == null") < campaign.index("benchmarkStore.createCampaign")
    assert campaign.index("benchmarkEmbedding == null") < campaign.index("api.askBenchmark(")
    assert 'response.put("benchmark_retrieval_mode", "HYBRID_REQUESTED")' in campaign
    assert 'return embedWithDiagnostics("Autotest local de recherche documentaire Dikévia.")' in runtime
    assert '0.99..1.01' in runtime and 'array.length() != 384' in runtime
    assert 'response.optString("retrieval_mode")' in store
    assert 'response.opt("deadline_exceeded") as? Boolean' in store
    assert 'mapOf("legacy-v1" to 1, "legacy-v2" to 2)' in store
    assert '"benchmark_retrieval_mode"' in store
    assert '"NOT_RECORDED"' in store


def test_native_solon_mode_is_explicit_and_saved_per_campaign():
    activity = (JAVA / "NativePreviewActivity.kt").read_text(encoding="utf-8")
    store = (JAVA / "core/benchmark/NativeFptBenchmark.kt").read_text(encoding="utf-8")
    client = (JAVA / "core/api/DikeviaApiClient.kt").read_text(encoding="utf-8")
    screen = (JAVA / "feature/home/NativeHomeScreen.kt").read_text(encoding="utf-8")
    assert 'require(solonMode == FptBenchmarkMode.CLASSIC)' in client
    assert '.put("question", question)' in client.split("fun askBenchmark(", 1)[1].split("fun ask(", 1)[0]
    assert 'solonMode.requestQuestion(question)' not in client
    assert 'startBenchmarkRun(resumeCampaignId, FptBenchmarkMode.CLASSIC)' in activity
    assert 'existingRows.values.flatten().map { it.optString("revision") }' in activity
    assert 'modes != listOf(FptBenchmarkMode.CLASSIC)' in activity
    assert 'FptBenchmarkMode.ordered(modes, index)' in activity
    assert 'expectedRevision != null && revision != expectedRevision' in activity
    assert 'requireMode(response, campaignMode(scope, campaignId))' in store
    assert '"solon_benchmark", solonTelemetry(response)' in store
    assert 'onStartSolonBenchmark' not in screen
    assert 'campaign.solonMode == FptBenchmarkMode.CLASSIC' in screen


def test_native_gemini_30_bundles_only_exact_reference_questions():
    root = Path(__file__).resolve().parents[2]
    source = json.loads((root / "docs/quality/gemini_fpt_30_questions_v1.json").read_text(encoding="utf-8"))
    asset = json.loads((root / "android/app/src/main/assets/fpt_gemini_questions_30.json").read_text(encoding="utf-8"))
    assert asset["benchmark"] == "GEMINI_FPT_30_V1"
    assert asset["cases"] == [{"id": c["id"], "question": c["question"]} for c in source["cases"]]
    assert len(asset["cases"]) == 30
    assert set(asset) == {"schema_version", "benchmark", "cases"}
