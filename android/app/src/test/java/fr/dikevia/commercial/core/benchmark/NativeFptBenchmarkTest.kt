package fr.dikevia.commercial.core.benchmark

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class NativeFptBenchmarkTest {
    @get:Rule val folder = TemporaryFolder()

    private val user = "00000000-0000-0000-0000-000000000001"
    private val org = "00000000-0000-0000-0000-000000000002"
    private val otherOrg = "00000000-0000-0000-0000-000000000003"

    private fun store(version: String = "0.3.1-beta (4)") = NativeFptBenchmark(folder.root, version) {
        JSONObject()
            .put("schema_version", "1.0").put("benchmark", "FPT_Juridique_100_Questions")
            .put("cases", JSONArray((1..100).map {
                JSONObject().put("id", "FPT-%03d".format(java.util.Locale.ROOT, it)).put("question", "Question $it ?")
            })).toString()
    }

    private fun payload(
        status: String = "PARTIELLEMENT_VERIFIE",
        mode: String? = "HYBRID",
        timeout: Boolean? = false,
        model: String? = "gemini-fallback",
    ) = JSONObject()
        .put("answer", "Réponse documentée")
        .put("verification_status", status)
        .put("sources", JSONArray())
        .put("revision", "0123456789abcdef")
        .put("retrieval_mode", mode ?: JSONObject.NULL)
        .put("deadline_exceeded", timeout ?: JSONObject.NULL)
        .put("answer_model", model ?: JSONObject.NULL)
        .put("access_token", "NEVER_EXPORT")

    @Test fun completedCampaignArchivesAndAnotherStartsAtZero() {
        val store = store()
        val first = store.createCampaign(user, org)
        for (case in store.questions()) store.record(user, org, first, case, payload(), 20_000)
        val second = store.createCampaign(user, org)

        assertEquals(0, store.readAnswers(user, org, second).size)
        val history = store.history(user, org)
        assertEquals(second, history.first().id)
        assertTrue(history.last().archived)
        assertEquals(100, history.last().metrics.responses)
        assertEquals("0.3.1-beta (4)", history.last().apkVersions.single())
        assertEquals("0123456789abcdef", history.last().revisions.single())
        assertEquals("gemini-fallback", history.last().models.single())
        val export = store.export(user, org, first).decodeToString()
        assertFalse(export.contains("NEVER_EXPORT"))
        assertEquals(100, JSONObject(export).getJSONArray("responses").length())
        assertEquals(0, JSONObject(store.export(user, org, second).decodeToString()).getJSONArray("responses").length())
    }

    @Test fun interruptedCampaignResumesWithoutDuplicatesAndIsTenantScoped() {
        val before = store()
        val id = before.createCampaign(user, org)
        val case = before.questions().first()
        before.recordClientTimeout(user, org, id, case, 70_000)
        before.record(user, org, id, case, payload("NON_VERIFIE", "LEXICAL_FALLBACK", true), 23_000)

        val after = store("0.3.2-beta (5)")
        assertEquals(listOf(case.id), after.readAnswers(user, org, id).map { it.getString("id") })
        assertThrows(IllegalArgumentException::class.java) {
            after.record(user, org, id, case, payload(), 22_000)
        }
        after.record(user, org, id, after.questions()[1], payload(), 24_000)
        val summary = after.history(user, org).single()
        assertEquals(setOf("0.3.1-beta (4)", "0.3.2-beta (5)"), summary.apkVersions.toSet())
        assertEquals(2, summary.metrics.responses)
        assertEquals(1, summary.metrics.abstentions)
        assertEquals(1, summary.metrics.serverTimeouts)
        assertEquals(1, summary.metrics.clientTimeouts)
        assertTrue(after.history(user, otherOrg).isEmpty())
        assertThrows(IllegalArgumentException::class.java) { after.export(user, otherOrg, id) }
    }

    @Test fun embeddingDiagnosticsPreserveOnlyMeasuredStagesAndRemainOptional() {
        val store = store()
        val campaign = store.createCampaign(user, org)
        val cases = store.questions()
        val result = payload().put("embedding_diagnostics", JSONObject()
            .put("status", "ENCODED").put("encoding_ms", 185).put("readiness_ms", 1_234L)
            .put("page_attempts", 2).put("page_http_status", 503).put("webview_major", 129)
            .put("failure_code", "CSP_BLOCKED").put("vector", JSONArray().put(0.5)).put("error", "PRIVATE"))
        store.record(user, org, campaign, cases[0], result, 10_000)
        store.record(user, org, campaign, cases[1], payload(), 20_000)
        val answers = JSONObject(store.export(user, org, campaign).decodeToString()).getJSONArray("responses")
        val diagnostic = answers.getJSONObject(0).getJSONObject("embedding_diagnostics")
        assertEquals(185L, diagnostic.getLong("encoding_ms"))
        assertEquals(1_234L, diagnostic.getLong("readiness_ms"))
        assertEquals(2, diagnostic.getInt("page_attempts"))
        assertEquals(503, diagnostic.getInt("page_http_status"))
        assertEquals(129, diagnostic.getInt("webview_major"))
        assertEquals("CSP_BLOCKED", diagnostic.getString("failure_code"))
        assertFalse(diagnostic.has("vector"))
        assertFalse(diagnostic.has("error"))
        assertFalse(answers.getJSONObject(1).has("embedding_diagnostics"))
    }

    @Test fun comparisonMatchesCaseIdsAndKeepsUnknownTelemetrySeparate() {
        val store = store()
        val a = store.createCampaign(user, org)
        val b = store.createCampaign(user, org)
        val cases = store.questions()
        store.record(user, org, a, cases[0], payload(mode = null, timeout = null, model = null), 31_000)
        store.record(user, org, a, cases[1], payload(), 100_000)
        store.record(user, org, b, cases[0], payload(mode = "NOT_RUN"), 14_000)
        val comparison = store.compare(user, org, a, b)
        assertEquals(1, comparison.pairedQuestions)
        assertEquals(-17_000L, comparison.medianDeltaMs)
        assertEquals(mapOf("UNREPORTED" to 1), comparison.reference.retrievalModes)
        assertEquals(mapOf("NOT_RUN" to 1), comparison.candidate.retrievalModes)
        assertEquals(0, comparison.reference.knownServerTimeouts)
        assertEquals(1, comparison.candidate.knownServerTimeouts)
    }

    @Test fun bothLegacyFilesAppearInHistoryAndAreKeptVerbatim() {
        val store = store()
        val hash = java.security.MessageDigest.getInstance("SHA-256")
            .digest("$user:$org".toByteArray()).joinToString("") { "%02x".format(it) }
        val record = payload(mode = null, timeout = null, model = null)
            .put("id", store.questions()[0].id).put("question", store.questions()[0].question)
            .put("elapsed_ms", 33_000).put("collected_at", "2026-12-02T00:00:00Z")
            .put("benchmark_retrieval_mode", "LEXICAL_FALLBACK").toString() + "\n"
        val files = (1..2).map { version ->
            java.io.File(folder.root, "fpt_legal_benchmark_v${version}_${hash}.jsonl").apply { writeText(record) }
        }

        val id = store.createCampaign(user, org)
        assertEquals(setOf(id, "legacy-v1", "legacy-v2"), store.history(user, org).map { it.id }.toSet())
        assertEquals(mapOf("UNREPORTED" to 1), store.history(user, org).last().metrics.retrievalModes)
        assertTrue(files.all { it.readText() == record })
        assertTrue(store.readAnswers(user, org, id).isEmpty())
        store.record(user, org, "legacy-v2", store.questions()[1], payload(), 20_000)
        assertEquals(2, store.readAnswers(user, org, "legacy-v2").size)
        assertTrue(files.all { it.readText() == record })
    }

    @Test fun portableExportCanBeArchivedOnAnotherInstallationWithoutStartingACollection() {
        val source = store()
        val first = source.createCampaign(user, org)
        source.record(user, org, first, source.questions().first(), payload(), 20_000)
        val report = JSONObject(source.export(user, org, first).decodeToString())
        val target = store("0.3.2-beta (5)")
        val archived = target.importReport(user, otherOrg, report)
        assertNotEquals(first, archived)
        val history = target.history(user, otherOrg).single()
        assertTrue(history.archived)
        assertTrue(history.imported)
        assertEquals(listOf("0.3.1-beta (4)"), history.apkVersions)
        assertEquals(1, history.metrics.responses)
        val altered = JSONObject(report.toString())
        altered.getJSONArray("responses").getJSONObject(0).put("question", "Une autre question ?")
        assertThrows(IllegalArgumentException::class.java) { target.importReport(user, otherOrg, altered) }
        assertEquals(1, target.history(user, otherOrg).size)
    }

    @Test fun solonCampaignsPreserveModeAndMeasuredOutcome() {
        val store = store()
        val pair = java.util.UUID.randomUUID().toString()
        val off = store.createCampaign(user, org, FptBenchmarkMode.OFF, pair)
        val on = store.createCampaign(user, org, FptBenchmarkMode.ON, pair)
        val case = store.questions().first()
        val disabled = payload().put("solon_benchmark", JSONObject().put("mode", "OFF").put("status", "DISABLED"))
        val accepted = payload().put("solon_benchmark", JSONObject().put("mode", "ON")
            .put("status", "RANKING_ACCEPTED").put("candidates", 7).put("elapsed_ms", 7591).put("private", "NEVER_EXPORT"))
        assertThrows(IllegalArgumentException::class.java) {
            store.record(user, org, on, case, disabled, 20_000)
        }
        store.record(user, org, off, case, disabled, 40_000)
        store.record(user, org, on, case, accepted, 52_000)
        val resumed = store.history(user, org).associateBy { it.id }
        assertEquals(FptBenchmarkMode.ON, resumed.getValue(on).solonMode)
        assertEquals(pair, resumed.getValue(on).solonPairId)
        assertEquals(mapOf("RANKING_ACCEPTED" to 1), resumed.getValue(on).metrics.solonStatuses)
        assertEquals(7591L, resumed.getValue(on).metrics.solonAverageMs)
        assertEquals(1, store.compare(user, org, off, on).pairedQuestions)
        val report = JSONObject(store.export(user, org, on).decodeToString())
        assertFalse(report.toString().contains("NEVER_EXPORT"))
        val imported = store.importReport(user, otherOrg, report)
        val importedCampaign = store.history(user, otherOrg).single { it.id == imported }
        assertEquals(FptBenchmarkMode.ON, importedCampaign.solonMode)
        assertNull(importedCampaign.solonPairId)
    }

    @Test fun solonArmOrderAlternatesAndClassicIsUnchanged() {
        assertEquals("SOLON ON: Question ?", FptBenchmarkMode.ON.requestQuestion("Question ?"))
        assertEquals("Question ?", FptBenchmarkMode.CLASSIC.requestQuestion("Question ?"))
        val modes = FptBenchmarkMode.AB.campaignModes()
        assertEquals(listOf(FptBenchmarkMode.OFF, FptBenchmarkMode.ON), FptBenchmarkMode.ordered(modes, 0))
        assertEquals(listOf(FptBenchmarkMode.ON, FptBenchmarkMode.OFF), FptBenchmarkMode.ordered(modes, 1))
    }

    @Test fun geminiThirtyCampaignsAreSeparateAndExportExactQuestionIds() {
        val standard = store()
        val standardId = standard.createCampaign(user, org)
        val gemini = NativeFptBenchmark(folder.root, "test", FptBenchmarkDataset.GEMINI_30) {
            JSONObject().put("schema_version", "1.0").put("benchmark", "GEMINI_FPT_30_V1")
                .put("cases", JSONArray((1..30).map {
                    JSONObject().put("id", "Q%02d".format(java.util.Locale.ROOT, it)).put("question", "Gemini $it ?")
                })).toString()
        }
        assertEquals(30, gemini.questions().size)
        assertTrue(gemini.history(user, org).isEmpty())
        val id = gemini.createCampaign(user, org)
        gemini.record(user, org, id, gemini.questions().first(), payload(), 20_000)
        assertEquals(standardId, standard.history(user, org).single().id)
        assertEquals(id, gemini.history(user, org).single().id)
        val report = JSONObject(gemini.export(user, org, id).decodeToString())
        assertEquals("GEMINI_FPT_30_V1", report.getString("benchmark"))
        assertEquals(30, report.getInt("questions_total"))
        assertEquals("Q01", report.getJSONArray("responses").getJSONObject(0).getString("id"))
        assertThrows(IllegalArgumentException::class.java) { standard.importReport(user, org, report) }
        val imported = gemini.importReport(user, org, report)
        assertEquals(1, gemini.readAnswers(user, org, imported).size)
        assertTrue(gemini.history(user, otherOrg).isEmpty())
    }

}
