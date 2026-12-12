package fr.dikevia.commercial.core.benchmark

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.time.Instant
import java.util.UUID
import kotlin.math.roundToLong

enum class FptBenchmarkDataset(
    val total: Int, val asset: String, val benchmarkId: String,
    val idFormat: String, val directoryPrefix: String,
) {
    STANDARD_100(100, "fpt_questions_100.json", "FPT_Juridique_100_Questions", "FPT-%03d", "fpt_benchmark_campaigns_"),
    GEMINI_30(30, "fpt_gemini_questions_30.json", "GEMINI_FPT_30_V1", "Q%02d", "fpt_benchmark_gemini30_campaigns_");

    fun caseId(index: Int): String = idFormat.format(java.util.Locale.ROOT, index)
}

data class FptBenchmarkQuestion(val id: String, val question: String)

data class FptBenchmarkProgress(
    val available: Boolean = false,
    val running: Boolean = false,
    val completed: Int = 0,
    val total: Int = NativeFptBenchmark.TOTAL,
    val message: String = "",
    val campaigns: List<FptBenchmarkCampaign> = emptyList(),
    val comparison: FptBenchmarkComparison? = null,
)

data class FptBenchmarkCampaign(
    val id: String,
    val startedAt: Instant,
    val archived: Boolean,
    val imported: Boolean,
    internal val creationOrder: Int,
    val apkVersions: List<String>,
    val revisions: List<String>,
    val models: List<String>,
    val metrics: FptBenchmarkMetrics,
    val solonMode: FptBenchmarkMode = FptBenchmarkMode.CLASSIC,
    val solonPairId: String? = null,
)

data class FptBenchmarkMetrics(
    val responses: Int,
    val averageMs: Long?,
    val medianMs: Long?,
    val p95Ms: Long?,
    val abstentions: Int,
    val knownServerTimeouts: Int,
    val serverTimeouts: Int,
    val clientTimeouts: Int,
    val retrievalModes: Map<String, Int>,
    val solonStatuses: Map<String, Int> = emptyMap(),
    val solonAverageMs: Long? = null,
) {
    fun toJson(): JSONObject = JSONObject()
        .put("responses", responses)
        .put("average_ms", averageMs ?: JSONObject.NULL)
        .put("p50_ms", medianMs ?: JSONObject.NULL)
        .put("p95_ms", p95Ms ?: JSONObject.NULL)
        .put("abstentions", abstentions)
        .put("known_server_deadlines", knownServerTimeouts)
        .put("server_timeouts", serverTimeouts)
        .put("client_timeout_attempts", clientTimeouts)
        .put("retrieval_modes", JSONObject(retrievalModes))
        .put("solon_statuses", JSONObject(solonStatuses))
        .put("solon_average_accepted_ms", solonAverageMs ?: JSONObject.NULL)
}

data class FptBenchmarkComparison(
    val referenceId: String,
    val candidateId: String,
    val reference: FptBenchmarkMetrics,
    val candidate: FptBenchmarkMetrics,
    val pairedQuestions: Int,
    val medianDeltaMs: Long?,
)

/**
 * Store one atomic file per response and timeout, under the authenticated user and
 * organization. A new campaign allocates a fresh directory. Legacy JSONL files
 * remain readable and any resumed cases are saved separately.
 */
class NativeFptBenchmark(
    private val filesDir: File,
    private val apkVersion: String,
    private val dataset: FptBenchmarkDataset = FptBenchmarkDataset.STANDARD_100,
    private val readQuestions: () -> String,
) {
    constructor(context: Context, apkVersion: String, dataset: FptBenchmarkDataset = FptBenchmarkDataset.STANDARD_100) :
        this(context.filesDir, apkVersion, dataset, {
            context.assets.open(dataset.asset).bufferedReader(Charsets.UTF_8).use { it.readText() }
        })

    companion object {
        const val TOTAL = 100
        const val ASSET_NAME = "fpt_questions_100.json"
        private const val BENCHMARK = "FPT_Juridique_100_Questions"
        private val LEGACY_IDS = mapOf("legacy-v1" to 1, "legacy-v2" to 2)
        private val RETRIEVAL_MODES = setOf("HYBRID", "LEXICAL", "LEXICAL_FALLBACK", "NOT_RUN", "SEMANTIC_VECTOR")
        private val STATUSES = setOf("VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE")
        private val storageLock = Any()
    }

    private val canonicalQuestions by lazy {
        val json = JSONObject(readQuestions())
        require(json.getString("schema_version") == "1.0" && json.getString("benchmark") == dataset.benchmarkId)
        val cases = json.getJSONArray("cases")
        require(cases.length() == dataset.total)
        (0 until cases.length()).map { index ->
            val item = cases.getJSONObject(index)
            val id = item.getString("id")
            require(id == dataset.caseId(index + 1))
            val text = item.getString("question").trim()
            require(text.isNotBlank())
            FptBenchmarkQuestion(id, text)
        }
    }
    private val questionById by lazy { questions().associateBy { it.id } }
    private val questionsHash by lazy { sha256(questions().joinToString("\n") { "${it.id}\n${it.question}" }) }

    fun questions(): List<FptBenchmarkQuestion> = canonicalQuestions

    private fun sha256(value: String): String = MessageDigest.getInstance("SHA-256")
        .digest(value.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

    private fun scope(userId: String, organizationId: String): String =
        sha256("${UUID.fromString(userId)}:${UUID.fromString(organizationId)}")

    private fun root(scope: String) = File(filesDir, "${dataset.directoryPrefix}$scope")
    private fun legacy(scope: String, campaignId: String): File? =
        if (dataset == FptBenchmarkDataset.STANDARD_100) {
            LEGACY_IDS[campaignId]?.let { File(filesDir, "fpt_legal_benchmark_v${it}_${scope}.jsonl") }
        } else null

    private fun campaignDir(scope: String, campaignId: String): File {
        require(campaignId in LEGACY_IDS || runCatching { UUID.fromString(campaignId).toString() == campaignId }.getOrDefault(false))
        return File(root(scope), campaignId)
    }

    // The temporary file and destination are on the same Android filesystem.
    private fun writeNew(file: File, data: JSONObject) = synchronized(storageLock) {
        val directory = requireNotNull(file.parentFile)
        check(directory.isDirectory || directory.mkdirs())
        require(!file.exists()) { "Ce résultat est déjà enregistré." }
        val temporary = File.createTempFile("pending-", ".tmp", directory)
        try {
            FileOutputStream(temporary).use {
                it.write(data.toString().toByteArray(Charsets.UTF_8))
                it.fd.sync()
            }
            check(temporary.renameTo(file)) { "Impossible d'enregistrer la campagne." }
        } finally {
            temporary.delete()
        }
    }

    fun createCampaign(userId: String, organizationId: String,
                       solonMode: FptBenchmarkMode = FptBenchmarkMode.CLASSIC,
                       solonPairId: String? = null): String = synchronized(storageLock) {
        require(solonMode != FptBenchmarkMode.AB)
        require(solonPairId == null || (solonMode in setOf(FptBenchmarkMode.OFF, FptBenchmarkMode.ON)
            && UUID.fromString(solonPairId).toString() == solonPairId))
        val scope = scope(userId, organizationId)
        val id = UUID.randomUUID().toString()
        val order = ids(scope).count { it !in LEGACY_IDS } + 1
        writeNew(
            File(campaignDir(scope, id), "campaign.json"),
            JSONObject().put("created_at", Instant.now().toString())
                .put("apk_version", apkVersion)
                .put("creation_order", order)
                .put("questions_sha256", questionsHash)
                .put("solon_mode", solonMode.name).put("solon_pair_id", solonPairId ?: JSONObject.NULL),
        )
        id
    }

    private fun readManifest(scope: String, id: String): JSONObject {
        val file = File(campaignDir(scope, id), "campaign.json")
        require(file.isFile) { "Campagne introuvable." }
        return JSONObject(file.readText()).also { require(it.getString("questions_sha256") == questionsHash) }
    }

    private fun requireCampaign(scope: String, id: String) {
        if (legacy(scope, id)?.isFile == true) return
        readManifest(scope, id)
    }

    private fun JSONObject.text(key: String): String? =
        (opt(key) as? String)?.trim()?.takeIf { it.isNotEmpty() }

    private fun manifestMode(manifest: JSONObject?): FptBenchmarkMode =
        (manifest?.text("solon_mode")?.let { FptBenchmarkMode.valueOf(it) } ?: FptBenchmarkMode.CLASSIC)
            .also { require(it != FptBenchmarkMode.AB) }

    private fun campaignMode(scope: String, id: String): FptBenchmarkMode =
        if (id in LEGACY_IDS) FptBenchmarkMode.CLASSIC else manifestMode(readManifest(scope, id))

    private fun solonTelemetry(row: JSONObject): JSONObject? {
        val raw = row.optJSONObject("solon_benchmark") ?: return null
        val mode = runCatching { FptBenchmarkMode.valueOf(raw.optString("mode")) }.getOrNull() ?: return null
        val status = raw.optString("status")
        if (!mode.acceptsStatus(status)) return null
        val result = JSONObject().put("mode", mode.name).put("status", status)
        val candidates = raw.opt("candidates")
        if (candidates is Int && candidates in 0..8) result.put("candidates", candidates)
        val elapsed = raw.opt("elapsed_ms")
        if (elapsed is Int && elapsed in 0..70_000 || elapsed is Long && elapsed in 0L..70_000L)
            result.put("elapsed_ms", elapsed)
        if (status == "RANKING_ACCEPTED" &&
            (result.optInt("candidates", -1) < 2 || !result.has("elapsed_ms"))) return null
        return result
    }

    private fun requireMode(row: JSONObject, mode: FptBenchmarkMode) {
        if (mode != FptBenchmarkMode.CLASSIC)
            require(solonTelemetry(row)?.optString("mode") == mode.name) {
                "Le serveur n'a pas confirmé le mode Solon de cette campagne."
            }
    }

    private fun embeddingDiagnostics(row: JSONObject): JSONObject? {
        val raw = row.optJSONObject("embedding_diagnostics") ?: return null
        val status = raw.optString("status")
        if (status !in setOf(
            "ENCODED", "NOT_INITIALIZED", "PAGE_NETWORK", "PAGE_HTTP", "MODEL_FAILED",
            "ENCODING_FAILED", "ENCODING_TIMEOUT", "INTERRUPTED",
        )) return null
        val diagnostic = JSONObject().put("status", status)
        for (key in listOf("encoding_ms", "readiness_ms", "page_attempts")) {
            val value = raw.opt(key)
            if ((value is Int && value >= 0) || (value is Long && value >= 0L)) diagnostic.put(key, value)
        }
        val httpStatus = raw.opt("page_http_status")
        if (httpStatus is Int && httpStatus in 100..599) diagnostic.put("page_http_status", httpStatus)
        val webViewMajor = raw.opt("webview_major")
        if (webViewMajor is Int && webViewMajor in 1..999) diagnostic.put("webview_major", webViewMajor)
        val failureCode = raw.optString("failure_code")
        if (failureCode in setOf(
            "WASM_UNAVAILABLE", "WASM_INITIALIZATION", "TOKENIZER_DOWNLOAD", "TOKENIZER_INITIALIZATION",
            "MODEL_DOWNLOAD", "ASSET_DOWNLOAD", "ONNX_INITIALIZATION", "MODEL_INITIALIZATION_FAILED",
            "WARMUP_INFERENCE", "WARMUP_INVALID_VECTOR", "CSP_BLOCKED", "WARMUP_TIMEOUT",
            "WORKER_LOAD_FAILED", "WORKER_START_FAILED", "MODEL_RUNTIME_FAILED",
        )) diagnostic.put("failure_code", failureCode)
        return diagnostic
    }

    private fun answerRecord(
        item: FptBenchmarkQuestion, response: JSONObject, elapsedMs: Long,
        collectedAt: String?, version: String?,
    ): JSONObject {
        require(elapsedMs >= 0)
        val status = response.optString("verification_status")
        require(status in STATUSES)
        val answer = response.text("answer") ?: error("Réponse Juris vide.")
        val sources = response.optJSONArray("sources") ?: error("Sources manquantes.")
        return JSONObject()
            .put("id", item.id).put("question", item.question)
            .put("answer", answer).put("verification_status", status).put("sources", sources)
            .put("retrieval_mode", response.optString("retrieval_mode").takeIf { it in RETRIEVAL_MODES } ?: JSONObject.NULL)
            .put("revision", response.text("revision")?.takeUnless { it == "unknown" } ?: JSONObject.NULL)
            .put("answer_model", response.text("answer_model") ?: JSONObject.NULL)
            .put("deadline_exceeded", (response.opt("deadline_exceeded") as? Boolean) ?: JSONObject.NULL)
            .put("benchmark_retrieval_mode", response.optString("benchmark_retrieval_mode").takeIf {
                it in setOf("HYBRID_REQUESTED", "LEXICAL_FALLBACK")
            } ?: "NOT_RECORDED")
            .put("embedding_diagnostics", embeddingDiagnostics(response))
            .put("solon_benchmark", solonTelemetry(response))
            .put("elapsed_ms", elapsedMs).put("request_id", response.optString("request_id"))
            .put("collected_at", collectedAt ?: JSONObject.NULL)
            .put("apk_version", version ?: JSONObject.NULL)
    }

    private fun answers(scope: String, id: String): List<JSONObject> {
        requireCampaign(scope, id)
        val previous = legacy(scope, id)?.takeIf(File::isFile)?.useLines { lines ->
            lines.filter(String::isNotBlank).map { JSONObject(it) }.toList()
        }.orEmpty()
        val files = File(campaignDir(scope, id), "answers").listFiles().orEmpty()
        val rows = previous + files.filter { it.extension == "json" }.map { JSONObject(it.readText()) }
        val byId = rows.associateBy { it.getString("id") }
        require(byId.size == rows.size && byId.keys.all(questionById::containsKey))
        return questions().mapNotNull { item ->
            val row = byId[item.id] ?: return@mapNotNull null
            require(row.getString("question") == item.question)
            requireMode(row, campaignMode(scope, id))
            answerRecord(item, row, row.getLong("elapsed_ms"), row.text("collected_at"), row.text("apk_version"))
        }
    }

    fun readAnswers(userId: String, organizationId: String, campaignId: String): List<JSONObject> =
        answers(scope(userId, organizationId), campaignId)

    @Synchronized
    fun record(userId: String, organizationId: String, campaignId: String, item: FptBenchmarkQuestion,
               response: JSONObject, elapsedMs: Long) {
        val scope = scope(userId, organizationId)
        requireCampaign(scope, campaignId)
        require(questionById[item.id] == item)
        requireMode(response, campaignMode(scope, campaignId))
        if (campaignId in LEGACY_IDS) require(answers(scope, campaignId).none { it.getString("id") == item.id })
        writeNew(File(campaignDir(scope, campaignId), "answers/${item.id}.json"),
            answerRecord(item, response, elapsedMs, Instant.now().toString(), apkVersion))
    }

    @Synchronized
    fun recordClientTimeout(userId: String, organizationId: String, campaignId: String,
                            item: FptBenchmarkQuestion, elapsedMs: Long) {
        val scope = scope(userId, organizationId)
        requireCampaign(scope, campaignId)
        require(questionById[item.id] == item && elapsedMs >= 0)
        writeNew(File(campaignDir(scope, campaignId), "timeouts/${UUID.randomUUID()}.json"),
            JSONObject().put("id", item.id).put("elapsed_ms", elapsedMs)
                .put("collected_at", Instant.now().toString()).put("apk_version", apkVersion))
    }

    private fun timeouts(scope: String, id: String): List<JSONObject> =
        File(campaignDir(scope, id), "timeouts").listFiles().orEmpty()
            .filter { it.extension == "json" }.map { JSONObject(it.readText()) }
            .sortedBy { it.optString("collected_at") }

    private fun initialDate(scope: String, id: String, rows: List<JSONObject>): Instant {
        val file = legacy(scope, id)?.takeIf(File::isFile)
            ?: return Instant.parse(readManifest(scope, id).getString("created_at"))
        return rows.mapNotNull { row ->
            row.text("collected_at")?.let { runCatching { Instant.parse(it) }.getOrNull() }
        }.minOrNull() ?: Instant.ofEpochMilli(file.lastModified())
    }

    private fun ids(scope: String): List<String> =
        root(scope).listFiles().orEmpty().filter {
            it.name !in LEGACY_IDS && !it.name.startsWith("pending-") && File(it, "campaign.json").isFile
        }.map { it.name } + LEGACY_IDS.keys.filter { legacy(scope, it)?.isFile == true }

    private fun percentile(sorted: List<Long>, fraction: Double): Long? {
        if (sorted.isEmpty()) return null
        val index = fraction * (sorted.size - 1)
        val lower = index.toInt()
        return (sorted[lower].toDouble() +
            (sorted[(lower + 1).coerceAtMost(sorted.lastIndex)] - sorted[lower]) * (index - lower)).roundToLong()
    }

    private fun metrics(rows: List<JSONObject>, clientTimeouts: Int): FptBenchmarkMetrics {
        val latencies = rows.map { it.getLong("elapsed_ms") }.sorted()
        val deadlines = rows.mapNotNull { it.opt("deadline_exceeded") as? Boolean }
        val solon = rows.mapNotNull { solonTelemetry(it) }
        val acceptedTimes = solon.filter { it.optString("status") == "RANKING_ACCEPTED" }
            .map { it.getLong("elapsed_ms") }
        return FptBenchmarkMetrics(
            rows.size, latencies.takeIf { it.isNotEmpty() }?.average()?.roundToLong(),
            percentile(latencies, 0.5), percentile(latencies, 0.95),
            rows.count { it.optString("verification_status") == "NON_VERIFIE" },
            deadlines.size, deadlines.count { it }, clientTimeouts,
            rows.groupingBy { it.text("retrieval_mode") ?: "UNREPORTED" }.eachCount().toSortedMap(),
            solon.groupingBy { it.getString("status") }.eachCount().toSortedMap(),
            acceptedTimes.takeIf { it.isNotEmpty() }?.average()?.roundToLong(),
        )
    }

    private fun summarize(scope: String, id: String, rows: List<JSONObject>,
                          incidents: List<JSONObject>): FptBenchmarkCampaign {
        val manifest = if (id in LEGACY_IDS) null else readManifest(scope, id)
        return FptBenchmarkCampaign(
            id, initialDate(scope, id, rows), false, manifest?.optBoolean("imported") == true,
            manifest?.optInt("creation_order") ?: 0,
            (listOfNotNull(manifest?.text("apk_version")) + (rows + incidents).mapNotNull { it.text("apk_version") }).distinct(),
            rows.mapNotNull { it.text("revision") }.distinct(),
            rows.mapNotNull { it.text("answer_model") }.distinct(),
            metrics(rows, incidents.size),
            manifestMode(manifest), manifest?.text("solon_pair_id"),
        )
    }

    fun history(userId: String, organizationId: String): List<FptBenchmarkCampaign> {
        val scope = scope(userId, organizationId)
        return ids(scope).map { id -> summarize(scope, id, answers(scope, id), timeouts(scope, id)) }
            .sortedWith(compareByDescending<FptBenchmarkCampaign> { it.creationOrder }.thenByDescending { it.startedAt })
            .mapIndexed { index, item -> item.copy(archived = index > 0 || item.creationOrder == 0) }
    }

    fun compare(userId: String, organizationId: String, referenceId: String, candidateId: String): FptBenchmarkComparison {
        require(referenceId != candidateId)
        val scope = scope(userId, organizationId)
        val reference = answers(scope, referenceId).associateBy { it.getString("id") }
        val candidate = answers(scope, candidateId).associateBy { it.getString("id") }
        val paired = reference.keys.intersect(candidate.keys)
        val deltas = paired.map { candidate.getValue(it).getLong("elapsed_ms") - reference.getValue(it).getLong("elapsed_ms") }
        return FptBenchmarkComparison(
            referenceId, candidateId,
            metrics(paired.map(reference::getValue), timeouts(scope, referenceId).count { it.optString("id") in paired }),
            metrics(paired.map(candidate::getValue), timeouts(scope, candidateId).count { it.optString("id") in paired }),
            paired.size,
            percentile(deltas.sorted(), 0.5),
        )
    }

    fun export(userId: String, organizationId: String, campaignId: String): ByteArray {
        val scope = scope(userId, organizationId)
        val rows = answers(scope, campaignId)
        val incidents = timeouts(scope, campaignId)
        val campaign = summarize(scope, campaignId, rows, incidents)
        val report = JSONObject()
            .put("benchmark", dataset.benchmarkId).put("schema_version", "1.0")
            .put("campaign_id", campaignId).put("started_at", campaign.startedAt.toString())
            .put("imported", campaign.imported)
            .put("questions_sha256", questionsHash)
            .put("questions_total", dataset.total).put("responses_collected", rows.size)
            .put("solon_mode", campaign.solonMode.name).put("solon_pair_id", campaign.solonPairId ?: JSONObject.NULL)
            .put("apk_versions", JSONArray(campaign.apkVersions))
            .put("backend_revisions", JSONArray(campaign.revisions))
            .put("answer_models", JSONArray(campaign.models))
            .put("reliability_percent", JSONObject.NULL)
            .put("legal_validation", "HUMAN_REVIEW_NOT_PERFORMED")
            .put("exported_at", Instant.now().toString())
            .put("metrics", campaign.metrics.toJson())
            .put("client_timeouts", JSONArray(incidents))
            .put("responses", JSONArray(rows))
        return report.toString(2).toByteArray(Charsets.UTF_8)
    }

    fun importReport(userId: String, organizationId: String, report: JSONObject): String {
        require(report.optString("benchmark") == dataset.benchmarkId && report.optString("schema_version") == "1.0")
        require(report.optInt("questions_total") == dataset.total)
        require(report.text("questions_sha256") in setOf(null, questionsHash))
        val mode = manifestMode(report)
        val rows = report.getJSONArray("responses")
        require(rows.length() in 1..dataset.total && rows.length() == report.getInt("responses_collected"))
        val seen = mutableSetOf<String>()
        val records = (0 until rows.length()).map { index ->
            val row = rows.getJSONObject(index)
            val item = requireNotNull(questionById[row.getString("id")])
            require(seen.add(item.id) && row.getString("question") == item.question)
            requireMode(row, mode)
            answerRecord(item, row, row.getLong("elapsed_ms"), row.text("collected_at"), row.text("apk_version"))
        }
        val incidents = report.optJSONArray("client_timeouts") ?: JSONArray()
        val startedAt = report.text("started_at")?.let { Instant.parse(it) }
            ?: records.mapNotNull { row ->
                row.text("collected_at")?.let { runCatching { Instant.parse(it) }.getOrNull() }
            }.minOrNull() ?: Instant.now()
        val scope = scope(userId, organizationId)
        val id = UUID.randomUUID().toString()
        val staging = File(root(scope), "pending-$id")
        try {
            for (record in records) writeNew(File(staging, "answers/${record.getString("id")}.json"), record)
            for (index in 0 until incidents.length()) {
                val event = incidents.getJSONObject(index)
                val caseId = event.getString("id")
                val elapsed = event.getLong("elapsed_ms")
                require(caseId in questionById && elapsed >= 0)
                writeNew(File(staging, "timeouts/$index.json"),
                    JSONObject().put("id", caseId).put("elapsed_ms", elapsed)
                        .put("collected_at", event.text("collected_at") ?: JSONObject.NULL)
                        .put("apk_version", event.text("apk_version") ?: JSONObject.NULL))
            }
            writeNew(File(staging, "campaign.json"), JSONObject()
                .put("created_at", startedAt.toString()).put("questions_sha256", questionsHash).put("imported", true)
                .put("solon_mode", mode.name))
            check(staging.renameTo(campaignDir(scope, id))) { "Impossible d'archiver la campagne importée." }
            return id
        } finally {
            if (staging.exists()) staging.deleteRecursively()
        }
    }
}
