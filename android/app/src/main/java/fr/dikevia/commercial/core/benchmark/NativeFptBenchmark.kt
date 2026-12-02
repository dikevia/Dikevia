package fr.dikevia.commercial.core.benchmark

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.time.Instant
import java.util.UUID

/**
 * One-tap, resumable benchmark. Only public, generic FPT questions are bundled.
 * Actual answers are stored in app-private storage (allowBackup=false).
 *
 * No credentials, ID tokens, subject claims or chat conversation identifiers
 * are written to disk. A separate results file is used per verified user + tenant.
 * This module NEVER attributes a legal-accuracy percentage to collected answers.
 */
data class FptBenchmarkQuestion(val id: String, val question: String)

data class FptBenchmarkProgress(
    val available: Boolean = false,
    val running: Boolean = false,
    val completed: Int = 0,
    val total: Int = 100,
    val message: String = "",
)

class NativeFptBenchmark(private val context: Context) {
    companion object {
        const val TOTAL = 100
        const val ASSET_NAME = "fpt_questions_100.json"
    }

    private fun validateId(value: String): String =
        UUID.fromString(value).toString()

    private fun resultsFile(userId: String, organizationId: String): File {
        val scope = "${validateId(userId)}:${validateId(organizationId)}"
        val hashed = MessageDigest.getInstance("SHA-256")
            .digest(scope.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        return File(context.filesDir, "fpt_legal_benchmark_v2_${hashed}.jsonl")
    }

    fun questions(): List<FptBenchmarkQuestion> {
        val json = context.assets.open(ASSET_NAME).bufferedReader(Charsets.UTF_8)
            .use { JSONObject(it.readText()) }
        require(json.getString("schema_version") == "1.0")
        require(json.getString("benchmark") == "FPT_Juridique_100_Questions")
        val cases = json.getJSONArray("cases")
        require(cases.length() == TOTAL) { "Le référentiel doit comporter 100 questions." }
        return (0 until cases.length()).map { index ->
            val item = cases.getJSONObject(index)
            val id = item.getString("id")
            require(id == "FPT-%03d".format(java.util.Locale.ROOT, index + 1)) {
                "Référentiel FPT non ordonné ou incomplet."
            }
            val question = item.getString("question").trim()
            require(question.isNotBlank())
            FptBenchmarkQuestion(id, question)
        }
    }

    /**
     * Refuse duplicate or malformed records rather than silently counting
     * an incomplete or partially-written file as a successful response.
     */
    fun readAnswers(userId: String, organizationId: String): List<JSONObject> {
        val file = resultsFile(userId, organizationId)
        if (!file.exists()) return emptyList()
        val knownQuestions = questions().associateBy { it.id }
        val seen = mutableSetOf<String>()
        val answers = mutableListOf<JSONObject>()
        file.forEachLine(Charsets.UTF_8) { line ->
            if (line.isNotBlank()) {
                val record = JSONObject(line)
                val id = record.getString("id")
                require(id in knownQuestions && seen.add(id)) { "Résultat invalide ou dupliqué : $id" }
                require(record.getString("question") == knownQuestions[id]?.question)
                require(record.optString("answer").isNotBlank())
                require(record.optString("verification_status") in
                    setOf("VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE"))
                require(record.optJSONArray("sources") != null)
                answers.add(record)
            }
        }
        return answers
    }

    fun record(
        userId: String,
        organizationId: String,
        item: FptBenchmarkQuestion,
        response: JSONObject,
        elapsedMs: Long,
    ) {
        require(elapsedMs >= 0)
        require(item in questions())
        val records = readAnswers(userId, organizationId)
        require(records.none { it.getString("id") == item.id }) { "Cas déjà enregistré." }
        val status = response.optString("verification_status")
        require(status in setOf("VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE"))
        val answer = response.optString("answer").trim()
        require(answer.isNotEmpty()) { "Réponse Juris vide." }
        val sources = response.optJSONArray("sources") ?: error("Sources manquantes.")
        val record = JSONObject()
            .put("id", item.id)
            .put("question", item.question)
            .put("answer", answer)
            .put("verification_status", status)
            .put("sources", JSONArray(sources.toString()))
            .put("retrieval_mode", response.optString("retrieval_mode").takeIf {
                it in setOf("HYBRID", "LEXICAL", "LEXICAL_FALLBACK", "NOT_RUN")
            } ?: JSONObject.NULL)
            .put("revision", response.optString("revision").takeIf { it.isNotBlank() } ?: JSONObject.NULL)
            .put("deadline_exceeded", if (response.has("deadline_exceeded")) {
                response.optBoolean("deadline_exceeded")
            } else JSONObject.NULL)
            .put(
                "benchmark_retrieval_mode",
                response.optString("benchmark_retrieval_mode").takeIf {
                    it in setOf("HYBRID_REQUESTED", "LEXICAL_FALLBACK")
                } ?: "NOT_RECORDED"
            )
            .put("elapsed_ms", elapsedMs)
            .put("request_id", response.optString("request_id"))
            .put("collected_at", Instant.now().toString())
        val file = resultsFile(userId, organizationId)
        FileOutputStream(file, true).use { output ->
            output.write((record.toString() + "\n").toByteArray(Charsets.UTF_8))
            output.fd.sync()
        }
    }

    fun export(userId: String, organizationId: String): ByteArray {
        val questions = questions()
        val byId = readAnswers(userId, organizationId).associateBy { it.getString("id") }
        val report = JSONObject()
            .put("benchmark", "FPT_Juridique_100_Questions")
            .put("schema_version", "1.0")
            .put("questions_total", TOTAL)
            .put("responses_collected", byId.size)
            .put("reliability_percent", JSONObject.NULL)
            .put("legal_validation", "HUMAN_REVIEW_NOT_PERFORMED")
            .put("exported_at", Instant.now().toString())
            .put("responses", JSONArray().apply {
                questions.forEach { q -> byId[q.id]?.let { put(it) } }
            })
        return report.toString(2).toByteArray(Charsets.UTF_8)
    }

    fun deleteResults(userId: String, organizationId: String) {
        val file = resultsFile(userId, organizationId)
        if (file.exists() && !file.delete()) error("Impossible d'effacer la recette locale.")
    }
}
