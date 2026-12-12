package fr.dikevia.commercial.core.api

import fr.dikevia.commercial.BuildConfig
import fr.dikevia.commercial.core.benchmark.FptBenchmarkMode
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URI
import java.net.Proxy
import java.net.UnknownHostException

data class DikeviaOrganization(
    val id: String,
    val displayName: String,
    val role: String
)


data class DikeviaInstanceSession(
    val id: String,
    val instanceCode: String,
    val title: String,
    val meetingDate: String?,
    val meetingStatus: String,
    val agenda: List<String>,
    val preparation: String,
    val questions: List<String>,
    val documents: List<String>,
    val minutes: String,
    val actionItems: List<String>
)

data class DikeviaConversation(
    val id: String,
    val title: String,
    val updatedAt: String,
    val messageCount: Int,
    val lastMessage: String,
    val publicService: String
)

data class DikeviaStoredMessage(
    val role: String,
    val content: String,
    val sources: List<DikeviaChatSource> = emptyList(),
    val clarificationQuestion: String? = null
)

data class DikeviaChatSource(val id: String, val label: String, val url: String?)

data class DikeviaLegalDossier(
    val id: String,
    val conversationId: String,
    val content: JSONObject,
    val updatedAt: String,
    val unionWorkspaceEnabled: Boolean = false,
    val followups: List<Pair<String, String>> = emptyList()
)

private fun parseLegalDossier(json: JSONObject, conversationId: String): DikeviaLegalDossier {
    val steps = json.optJSONArray("followups")
    return DikeviaLegalDossier(
        json.getString("id"), conversationId, json.getJSONObject("content"), json.optString("updated_at"),
        json.optBoolean("union_workspace_enabled"), buildList {
            for (index in 0 until (steps?.length() ?: 0)) {
                val step = steps?.optJSONObject(index) ?: continue
                val label = step.optString("label")
                val question = step.optString("question")
                if (label.isNotBlank() && question.isNotBlank()) add(label to question)
            }
        }
    )
}

data class DikeviaAnswer(
    val conversationId: String?,
    val answer: String,
    val verificationStatus: String,
    val sources: List<DikeviaChatSource>,
    val clarificationQuestion: String?
)

/**
 * Thin Android client for the existing authenticated Dikévia API.
 * Remote requests require HTTPS. The explicitly selected standard phone beta uses
 * only the same-device loopback API, with redirects and proxies disabled.
 */
class DikeviaApiClient {
    private val phoneHost = BuildConfig.DEBUG && BuildConfig.FLAVOR == "standard" && BuildConfig.PHONE_LOCAL_BACKEND
    private val baseUrl: String = if (phoneHost) "http://127.0.0.1:18000" else URI(BuildConfig.APP_URL).let { uri ->
        require(uri.scheme == "https" && !uri.host.isNullOrBlank() && uri.userInfo == null) {
            "L'URL API Dikévia doit être une origine HTTPS valide."
        }
        "${uri.scheme}://${uri.host}"
    }

    private fun connect(path: String): HttpURLConnection {
        require(path.startsWith("/") && !path.startsWith("//"))
        val url = URL(baseUrl + path)
        return (if (phoneHost) url.openConnection(Proxy.NO_PROXY) else url.openConnection())
            .let { it as HttpURLConnection }.apply { instanceFollowRedirects = false }
    }

    fun listChatConversations(accessToken: String, idToken: String, organizationId: String): List<DikeviaConversation> {
        val json = request("/api/v1/chat/conversations", "GET", accessToken, idToken, organizationId) as JSONArray
        return buildList {
            for (i in 0 until json.length()) {
                val item = json.getJSONObject(i)
                add(DikeviaConversation(
                    id = item.getString("id"),
                    title = item.optString("title", "Discussion sans titre"),
                    updatedAt = item.optString("updated_at"),
                    messageCount = item.optInt("message_count"),
                    lastMessage = item.optString("last_message"),
                    publicService = item.optString("public_service", "FPT")
                ))
            }
        }
    }

    fun searchLegalLibrary(accessToken: String, idToken: String, organizationId: String,
        query: String, effectiveDate: String?, caseLaw: Boolean): JSONObject {
        require(query.trim().length in 2..500)
        val date = effectiveDate?.also { require(isLegalLibraryDate(it)) { "Date invalide." } }
        val route = if (caseLaw) "/api/v1/legal/jurisprudence/administrative/search"
            else "/api/v1/legal/knowledge/search"
        val parameters = "?q=" + java.net.URLEncoder.encode(query.trim(), "UTF-8") +
            (date?.let { "&effective_date=" + it } ?: "") + (if (caseLaw) "" else "&limit=12")
        return request(route + parameters, "GET", accessToken, idToken, organizationId) as JSONObject
    }

    fun loadLegalDossier(
        accessToken: String, idToken: String, organizationId: String,
        conversationId: String, create: Boolean = false
    ): DikeviaLegalDossier? {
        val safeId = java.util.UUID.fromString(conversationId).toString()
        val path = "/api/v1/chat/conversations/$safeId/dossier"
        val json = try {
            request(path, if (create) "POST" else "GET", accessToken, idToken, organizationId) as JSONObject
        } catch (error: DikeviaApiException) {
            if (!create && error.statusCode == 404) return null
            throw error
        }
        return parseLegalDossier(json, safeId)
    }

    fun updateLegalDossier(
        accessToken: String, idToken: String, organizationId: String,
        dossier: DikeviaLegalDossier, fields: Map<String, String>
    ): DikeviaLegalDossier {
        val safeId = java.util.UUID.fromString(dossier.conversationId).toString()
        val status = dossier.content.optString("status")
        require(status in setOf("BROUILLON_A_VALIDER", "EN_REVISION")) { "Ce dossier n'est pas modifiable depuis cet écran." }
        require(dossier.updatedAt.isNotBlank()) { "Rechargez le dossier avant de le modifier." }
        val allowed = setOf("title", "employer", "objective", "facts_summary", "chronology",
            "instance_preparation", "action_plan", "conclusion") +
            if (dossier.unionWorkspaceEnabled) setOf("evidence_comparison", "defense_matrix", "working_draft") else emptySet()
        require(fields.isNotEmpty() && fields.keys.all { it in allowed })
        val content = JSONObject().put("status", status)
        fields.forEach { (key, value) -> content.put(key, value) }
        val payload = JSONObject().put("content", content)
            .put("expected_updated_at", dossier.updatedAt)
        val json = request("/api/v1/chat/conversations/$safeId/dossier", "PUT",
            accessToken, idToken, organizationId, payload) as JSONObject
        return parseLegalDossier(json, safeId)
    }

    fun downloadLegalDossierPdf(
        accessToken: String, idToken: String, organizationId: String, conversationId: String
    ): ByteArray {
        require(accessToken.isNotBlank() && idToken.isNotBlank())
        val safeId = java.util.UUID.fromString(conversationId).toString()
        val connection = connect("/api/v1/chat/conversations/$safeId/dossier/pdf")
        try {
            connection.requestMethod = "GET"
            connection.connectTimeout = 15_000
            connection.readTimeout = 60_000
            connection.useCaches = false
            connection.setRequestProperty("Accept", "application/pdf")
            connection.setRequestProperty("Authorization", "Bearer $accessToken")
            connection.setRequestProperty("X-OIDC-ID-Token", idToken)
            connection.setRequestProperty("X-Organization-ID", organizationId)
            val status = connection.responseCode
            if (status !in 200..299) {
                throw DikeviaApiException(status, "Le serveur n’a pas autorisé ou terminé l’export du dossier (HTTP $status).")
            }
            require(connection.contentType?.substringBefore(';')?.trim()?.equals("application/pdf", true) == true) {
                "Format de réponse PDF invalide."
            }
            val maxBytes = 10 * 1024 * 1024
            require(connection.contentLength <= maxBytes) { "PDF trop volumineux." }
            val output = java.io.ByteArrayOutputStream()
            connection.inputStream.use { input ->
                val buffer = ByteArray(8192)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    require(output.size() + count <= maxBytes) { "PDF trop volumineux." }
                    output.write(buffer, 0, count)
                }
            }
            val bytes = output.toByteArray()
            require(bytes.size >= 5 && String(bytes, 0, 5, Charsets.US_ASCII) == "%PDF-") {
                "Le serveur n'a pas retourné un PDF valide."
            }
            return bytes
        } finally {
            connection.disconnect()
        }
    }

    fun getChatMessages(accessToken: String, idToken: String, organizationId: String, conversationId: String): List<DikeviaStoredMessage> {
        val json = request("/api/v1/chat/conversations/$conversationId/messages", "GET", accessToken, idToken, organizationId) as JSONArray
        return buildList {
            for (i in 0 until json.length()) {
                val item = json.getJSONObject(i)
                val metadata = item.optJSONObject("metadata")
                    ?: (item.opt("metadata") as? String)?.let { runCatching { JSONObject(it) }.getOrNull() }
                add(DikeviaStoredMessage(
                    item.optString("role"), item.optString("content"),
                    chatSources(metadata?.optJSONArray("sources")),
                    metadata?.nonEmptyString("clarification_question")
                ))
            }
        }
    }

    fun deleteChatConversation(accessToken: String, idToken: String, organizationId: String, conversationId: String) {
        request("/api/v1/chat/conversations/$conversationId", "DELETE", accessToken, idToken, organizationId)
    }

    fun organizations(accessToken: String, idToken: String): List<DikeviaOrganization> {
        val json = request(
            "/api/v1/organizations",
            "GET",
            accessToken,
            idToken
        ) as JSONArray
        return buildList {
            for (index in 0 until json.length()) {
                val item = json.getJSONObject(index)
                add(
                    DikeviaOrganization(
                        id = item.getString("id"),
                        displayName = item.optString("display_name", "Organisation"),
                        role = item.optString("role", "MEMBER")
                    )
                )
            }
        }
    }


    fun listInstanceSessions(accessToken: String, idToken: String, organizationId: String): List<DikeviaInstanceSession> {
        val json = request("/api/v1/instances/sessions?limit=50", "GET", accessToken, idToken, organizationId) as JSONArray
        return buildList {
            for (index in 0 until json.length()) {
                val item = json.getJSONObject(index)
                add(parseInstanceSession(item))
            }
        }
    }

    fun createInstanceSession(
        accessToken: String,
        idToken: String,
        organizationId: String,
        instanceCode: String,
        title: String,
        meetingDate: String?,
        preparation: JSONObject,
        minutes: String
    ): DikeviaInstanceSession {
        require(instanceCode in setOf("CST", "CAP", "CCP", "F3SCT"))
        require(title.trim().length in 3..200) { "L'intitulé doit contenir entre 3 et 200 caractères." }
        val payload = JSONObject()
            .put("instance_code", instanceCode)
            .put("title", title.trim())
            .put("meeting_status", "PREPARATION")
            .put("agenda", JSONArray().put(JSONObject().put("title", preparation.optString("objet", title.trim()))))
            .put("preparation", preparation)
            .put("questions", JSONArray())
            .put("documents", JSONArray())
            .put("minutes", minutes)
            .put("action_items", JSONArray())
        if (!meetingDate.isNullOrBlank()) payload.put("meeting_date", meetingDate.trim())
        val response = request("/api/v1/instances/sessions", "POST", accessToken, idToken, organizationId, payload) as JSONObject
        return parseInstanceSession(response)
    }

    fun updateInstanceSession(
        accessToken: String,
        idToken: String,
        organizationId: String,
        session: DikeviaInstanceSession,
        minutes: String
    ): DikeviaInstanceSession {
        val payload = JSONObject().put("minutes", minutes)
        val response = request(
            "/api/v1/instances/sessions/${session.id}", "PUT",
            accessToken, idToken, organizationId, payload
        ) as JSONObject
        return parseInstanceSession(response)
    }

    private fun parseInstanceSession(item: JSONObject): DikeviaInstanceSession {
        fun readItems(key: String): List<String> {
            val array = item.optJSONArray(key) ?: return emptyList()
            return buildList {
                for (index in 0 until array.length()) {
                    val value = array.opt(index)
                    if (value != null && value != JSONObject.NULL) {
                        add(if (value is JSONObject || value is JSONArray) value.toString() else value.toString())
                    }
                }
            }
        }
        val preparation = item.optJSONObject("preparation")?.toString(2).orEmpty()
        return DikeviaInstanceSession(
            id = item.getString("id"),
            instanceCode = item.optString("instance_code"),
            title = item.optString("title"),
            meetingDate = item.optString("meeting_date").takeIf { it.isNotBlank() && it != "null" },
            meetingStatus = item.optString("meeting_status", "PREPARATION"),
            agenda = readItems("agenda"),
            preparation = preparation,
            questions = readItems("questions"),
            documents = readItems("documents"),
            minutes = item.optString("minutes", ""),
            actionItems = readItems("action_items")
        )
    }

    fun prepareInstance(
        accessToken: String,
        idToken: String,
        organizationId: String,
        instance: String,
        objet: String,
        meetingDate: String? = null
    ): String {
        val endpointInstance = when (instance.uppercase()) {
            "CST" -> "CST"
            "CAP" -> "CAP"
            "CCP" -> "CCP"
            "F3SCT", "FS" -> "FS"
            else -> throw IllegalArgumentException("Instance Dikévia inconnue.")
        }
        require(objet.isNotBlank()) { "Décrivez le point inscrit à l'ordre du jour." }
        val response = request(
            "/api/v1/instances/$endpointInstance/prepare",
            "POST",
            accessToken,
            idToken,
            organizationId,
            JSONObject().put("objet", objet.trim()).apply {
                if (!meetingDate.isNullOrBlank()) put("meeting_date", meetingDate.trim())
            }
        ) as JSONObject
        return response.toString(2)
    }

    /**
     * Authenticates founder status on the API. Client-side visibility is only
     * an affordance: the server remains the source of truth for entitlements.
     * The benchmark will not start on an account with billing enabled.
     */
    fun verifiedFounderBenchmarkUser(
        accessToken: String, idToken: String, organizationId: String
    ): String? {
        val billing = request(
            "/api/v1/billing/subscription", "GET",
            accessToken, idToken, organizationId
        ) as JSONObject
        // On private instances this flag is present. On standard instances,
        // /billing/subscription historically omits it even for free founders.
        // Missing is not the same as "billing enabled"; founder entitlement
        // is independently resolved by the authenticated server endpoint.
        if (!billing.optBoolean("founder_entitlement", false) ||
            (billing.has("billing_enabled") &&
                billing.optBoolean("billing_enabled", true))) return null
        val identity = request(
            "/api/v1/account/identity", "GET",
            accessToken, idToken, organizationId
        ) as JSONObject
        if (!identity.optBoolean("oidc_identity_verified", false)) return null
        return identity.optString("user_id").takeIf { id ->
            runCatching { java.util.UUID.fromString(id) }.isSuccess
        }
    }

    /**
     * Run a single real Juris request, keeping the complete citations for
     * later legal review. No conversation is reused between benchmark cases.
     * This method intentionally does not retry POST on HTTP failures.
     */
    fun askBenchmark(
        accessToken: String,
        idToken: String,
        organizationId: String,
        question: String,
        queryEmbedding: List<Float>? = null,
        solonMode: FptBenchmarkMode = FptBenchmarkMode.CLASSIC,
    ): JSONObject {
        require(question.isNotBlank())
        require(solonMode == FptBenchmarkMode.CLASSIC) { "Les modes expérimentaux sont retirés." }
        val payload = JSONObject()
            .put("question", question)
            .put("employer", "NATIONAL")
            .put("public_service", "FPT")
            .put("confirm_local_document_ai_transfer", false)
            .put("supports_conditional_status", true)
        // Match normal native chat: same model identifier, dimensions, and
        // float serialization. The API validates the model and vector again.
        if (queryEmbedding != null) {
            require(queryEmbedding.size == 384 && queryEmbedding.all { it.isFinite() }) {
                "Le vecteur de recherche doit contenir exactement 384 valeurs finies."
            }
            payload.put("query_embedding_model", "Xenova/paraphrase-multilingual-MiniLM-L12-v2")
            payload.put("query_embedding", JSONArray().apply {
                queryEmbedding.forEach { put(it.toDouble()) }
            })
        }
        return request(
            "/api/v1/chat/ask", "POST", accessToken, idToken,
            organizationId, payload
        ) as JSONObject
    }

    fun ask(
        accessToken: String,
        idToken: String,
        organizationId: String,
        question: String,
        publicService: String,
        employer: String,
        confirmLocalDocumentAiTransfer: Boolean,
        conversationId: String? = null,
        queryEmbedding: List<Float>? = null
    ): DikeviaAnswer {
        require(publicService in setOf("FPT", "FPE", "FPH")) { "Versant de la fonction publique invalide." }
        require(employer.isNotBlank()) { "Précisez l'employeur ou choisissez « National / non précisé »." }
        val payload = JSONObject()
            .put("employer", employer)
            .put("public_service", publicService)
            .put("question", question)
            .put("confirm_local_document_ai_transfer", confirmLocalDocumentAiTransfer)
            .put("supports_conditional_status", true)
        if (!conversationId.isNullOrBlank()) payload.put("conversation_id", conversationId)
        if (queryEmbedding != null) {
            require(queryEmbedding.size == 384 && queryEmbedding.all { it.isFinite() }) {
                "Le vecteur de recherche doit contenir exactement 384 valeurs finies."
            }
            payload.put("query_embedding_model", "Xenova/paraphrase-multilingual-MiniLM-L12-v2")
            payload.put("query_embedding", JSONArray().apply {
                queryEmbedding.forEach { put(it.toDouble()) }
            })
        }
        val response = request(
            "/api/v1/chat/ask",
            "POST",
            accessToken,
            idToken,
            organizationId,
            payload
        ) as JSONObject
        return DikeviaAnswer(
            conversationId = response.nonEmptyString("conversation_id"),
            answer = response.optString("answer", "Aucune réponse exploitable n'a été renvoyée."),
            verificationStatus = response.optString("verification_status", "NON_VERIFIE"),
            sources = chatSources(response.optJSONArray("sources")),
            clarificationQuestion = response.nonEmptyString("clarification_question")
        )
    }

    private fun JSONObject.nonEmptyString(key: String): String? =
        optString(key).trim().takeIf { it.isNotEmpty() && it != "null" }

    private fun chatSources(sources: JSONArray?): List<DikeviaChatSource> = buildList {
        if (sources == null) return@buildList
        for (index in 0 until sources.length()) {
            val source = sources.optJSONObject(index) ?: continue
            val title = source.nonEmptyString("title") ?: continue
            // The backend returns only the pages whose passages were selected.
            // A min/max range could incorrectly imply intermediate PDF pages were used.
            val exactPages = source.optJSONArray("page_numbers")?.let { values ->
                (0 until values.length())
                    .map { values.optInt(it, 0) }
                    .filter { it > 0 }
                    .distinct()
                    .sorted()
            }.orEmpty()
            val firstPage = source.optInt("page_start", 0)
            val lastPage = source.optInt("page_end", 0)
            val pageLabel = when {
                exactPages.size > 1 -> " (pages ${exactPages.joinToString(", ")})"
                exactPages.size == 1 -> " (page ${exactPages.first()})"
                firstPage <= 0 -> ""
                lastPage > firstPage -> " (pages $firstPage à $lastPage)"
                else -> " (page $firstPage)"
            }
            val reference = source.nonEmptyString("article") ?: source.nonEmptyString("case_number")
                ?: source.nonEmptyString("official_number")
            val label = if (reference != null && !title.contains(reference, ignoreCase = true)) {
                "$title, réf. $reference"
            } else title
            val privateSource = source.optString("source_type") in
                setOf("PERSONAL_DOCUMENT", "LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT") ||
                source.optBoolean("private_test_only") ||
                source.optString("reference_role") == "FOUNDER_PRIVATE_DOCUMENTARY_ONLY"
            val url = if (privateSource) null else listOfNotNull(
                source.nonEmptyString("official_url"), source.nonEmptyString("source_url")
            ).firstOrNull { candidate ->
                val uri = runCatching { URI(candidate) }.getOrNull()
                uri != null && uri.scheme.equals("https", ignoreCase = true) && uri.host != null && uri.userInfo == null
            }
            add(DikeviaChatSource(source.optString("source_id"), label + pageLabel, url))
        }
    }

    fun uploadChatAttachment(
        accessToken: String,
        idToken: String,
        filename: String,
        mimeType: String,
        bytes: ByteArray
    ): String {
        require(bytes.isNotEmpty()) { "Le fichier est vide." }
        require(bytes.size <= 20 * 1024 * 1024 || filename.endsWith(".zip", ignoreCase = true)) {
            "Le fichier dépasse la limite autorisée."
        }
        val safeName = filename.replace(Regex("[^A-Za-z0-9._-]"), "_").take(180).ifBlank { "piece_jointe" }
        val boundary = "DikeviaBoundary" + java.util.UUID.randomUUID().toString().replace("-", "")
        val isZip = safeName.endsWith(".zip", ignoreCase = true)
        val endpoint = if (isZip) "/api/v1/personal-documents/import-zip" else "/api/v1/personal-documents"
        val connection = connect(endpoint)
        try {
            connection.requestMethod = "POST"
            connection.connectTimeout = 15_000
            connection.readTimeout = 120_000
            connection.doOutput = true
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $accessToken")
            connection.setRequestProperty("X-OIDC-ID-Token", idToken)
            connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            connection.outputStream.use { output ->
                output.write("--$boundary\r\n".toByteArray())
                output.write("Content-Disposition: form-data; name=\"file\"; filename=\"$safeName\"\r\n".toByteArray())
                output.write("Content-Type: $mimeType\r\n\r\n".toByteArray())
                output.write(bytes)
                output.write("\r\n--$boundary--\r\n".toByteArray())
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val responseText = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (status == 204) return ""
            if (status !in 200..299) {
                val detail = runCatching { JSONObject(responseText).optString("detail") }.getOrNull()
                throw DikeviaApiException(status, detail?.takeIf { it.isNotBlank() } ?: "Le fichier n'a pas pu être analysé.")
            }
            val response = JSONObject(responseText)
            return if (isZip) {
                val documents = response.optJSONArray("documents") ?: JSONArray()
                buildString {
                    for (index in 0 until documents.length()) {
                        val document = documents.optJSONObject(index) ?: continue
                        val title = document.optString("title", "Document")
                        val text = document.optString("extracted_text")
                        if (text.isNotBlank()) {
                            append("\n\n--- ").append(title).append(" ---\n")
                            append(text.take(30_000))
                        } else {
                            append("\n\n--- ").append(title).append(" : aucun texte exploitable extrait ---")
                        }
                    }
                }.take(60_000)
            } else {
                val extracted = response.optString("extracted_text")
                if (extracted.isBlank()) {
                    "[Le fichier $safeName a été importé, mais aucun texte n'a pu être extrait automatiquement. Demander une version textuelle ou une meilleure numérisation.]"
                } else {
                    "--- Pièce jointe : $safeName ---\n" + extracted.take(60_000)
                }
            }
        } finally {
            connection.disconnect()
        }
    }

    private fun request(
        path: String,
        method: String,
        accessToken: String,
        idToken: String,
        organizationId: String? = null,
        body: JSONObject? = null
    ): Any {
        // DNS failures occur before an HTTP request reaches the server. Retrying
        // only UnknownHostException is therefore safe even for POST /chat/ask:
        // no duplicate request can have been processed by the API.
        var dnsAttempt = 0
        while (true) {
            try {
                return requestOnce(path, method, accessToken, idToken, organizationId, body)
            } catch (error: UnknownHostException) {
                if (dnsAttempt >= 2) {
                    throw DikeviaApiException(
                        0,
                        "Le serveur Dikévia est introuvable sur le réseau (erreur DNS). Vérifiez votre connexion Internet, puis réessayez."
                    )
                }
                try {
                    Thread.sleep(500L shl dnsAttempt)
                } catch (interrupted: InterruptedException) {
                    Thread.currentThread().interrupt()
                    throw DikeviaApiException(0, "La connexion au serveur Dikévia a été interrompue.")
                }
                dnsAttempt += 1
            }
        }
    }

    private fun requestOnce(
        path: String,
        method: String,
        accessToken: String,
        idToken: String,
        organizationId: String? = null,
        body: JSONObject? = null
    ): Any {
        require(accessToken.isNotBlank() && idToken.isNotBlank()) {
            "La session Auth0 ne contient pas les deux jetons requis."
        }
        val connection = connect(path)
        try {
            connection.requestMethod = method
            connection.connectTimeout = 15_000
            // Reliability-first chat budget: allow backend completion and transport margin.
            // Experimental requests retain their extra server-side budget and authorization.
            val question = body?.optString("question").orEmpty()
            val experimental = listOf("SOLON ON: ", "SOLON OFF: ", "GEMMA ON: ", "JURIS IA ON: ")
                .any { question.startsWith(it) }
            connection.readTimeout = when {
                path == "/api/v1/chat/ask" && experimental -> 210_000
                path == "/api/v1/chat/ask" -> 155_000
                else -> 120_000
            }
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $accessToken")
            connection.setRequestProperty("X-OIDC-ID-Token", idToken)
            if (organizationId != null) {
                connection.setRequestProperty("X-Organization-ID", organizationId)
            }
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val responseText = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (status == 204) return JSONObject()
            if (status !in 200..299) {
                val detail = try {
                    JSONObject(responseText).optString("detail").takeIf { it.isNotBlank() }
                } catch (_: Exception) {
                    null
                }
                throw DikeviaApiException(status, detail ?: "Le service Dikévia a refusé la requête.")
            }
            return if (responseText.trimStart().startsWith("[")) JSONArray(responseText)
            else JSONObject(responseText)
        } finally {
            connection.disconnect()
        }
    }
}

class DikeviaApiException(val statusCode: Int, message: String) : Exception(message)


internal fun isLegalLibraryDate(value: String): Boolean {
    if (!Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}").matches(value) || value.startsWith("0000")) return false
    val format = java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.ROOT).apply {
        isLenient = false
        calendar = java.util.GregorianCalendar(java.util.TimeZone.getTimeZone("UTC")).apply {
            gregorianChange = java.util.Date(Long.MIN_VALUE)
            isLenient = false
        }
    }
    val position = java.text.ParsePosition(0)
    return format.parse(value, position) != null && position.index == value.length
}
