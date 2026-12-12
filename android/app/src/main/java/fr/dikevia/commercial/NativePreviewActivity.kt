package fr.dikevia.commercial

import android.os.Bundle
import android.os.SystemClock
import androidx.core.view.WindowCompat
import android.widget.Toast
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.pdf.PdfDocument
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import androidx.activity.result.contract.ActivityResultContracts
import androidx.fragment.app.FragmentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.setValue
import fr.dikevia.commercial.core.api.DikeviaApiClient
import fr.dikevia.commercial.core.api.NativeQueryEmbeddingRuntime
import fr.dikevia.commercial.core.api.DikeviaOrganization
import fr.dikevia.commercial.core.api.DikeviaInstanceSession
import fr.dikevia.commercial.core.api.DikeviaConversation
import fr.dikevia.commercial.core.api.DikeviaLegalDossier
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.CancellationException
import fr.dikevia.commercial.core.auth.Auth0NativeAuth
import fr.dikevia.commercial.core.benchmark.NativeFptBenchmark
import fr.dikevia.commercial.core.benchmark.FptBenchmarkDataset
import fr.dikevia.commercial.core.benchmark.FptBenchmarkProgress
import fr.dikevia.commercial.core.benchmark.FptBenchmarkMode
import fr.dikevia.commercial.core.api.DikeviaApiException
import fr.dikevia.commercial.feature.home.NativeHomeScreen
import fr.dikevia.commercial.feature.home.INSTALLATION_TERRITORY_SCOPE
import fr.dikevia.commercial.feature.home.readTerritory
import fr.dikevia.commercial.feature.home.knownEmployerCode
import fr.dikevia.commercial.feature.home.JurisChatMessage
import fr.dikevia.commercial.feature.home.JurisChatAttachment
import com.auth0.android.result.Credentials
import java.net.SocketTimeoutException
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Native end-to-end preview: Auth0 -> organization membership -> existing chat API.
 * This activity remains isolated from the production launcher until Auth0 tenant
 * configuration and physical-device acceptance tests are complete.
 */
class NativePreviewActivity : FragmentActivity() {
    private lateinit var auth: Auth0NativeAuth
    private val api = DikeviaApiClient()
    private var queryEmbeddingRuntime: NativeQueryEmbeddingRuntime? = null
    private val io = Executors.newSingleThreadExecutor()
    private var textToSpeech: TextToSpeech? = null
    private var speaking by mutableStateOf(false)
    private var pendingPdfText: String? = null
    private var pendingZipAttachments: List<JurisChatAttachment> = emptyList()
    private val standardBenchmarkStore by lazy {
        NativeFptBenchmark(this, "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
    }
    private val geminiBenchmarkStore by lazy {
        NativeFptBenchmark(this, "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})", FptBenchmarkDataset.GEMINI_30)
    }
    private var benchmarkDataset by mutableStateOf(FptBenchmarkDataset.STANDARD_100)
    private val benchmarkStore: NativeFptBenchmark
        get() = if (benchmarkDataset == FptBenchmarkDataset.GEMINI_30) geminiBenchmarkStore else standardBenchmarkStore
    private var benchmarkProgress by mutableStateOf(FptBenchmarkProgress())
    private var benchmarkUserId: String? = null
    private var benchmarkStopFlag = AtomicBoolean(false)
    private var pendingBenchmarkExport: ByteArray? = null
    private var pendingBenchmarkImport: Pair<String, String>? = null
    private val openBenchmarkReport = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val scope = pendingBenchmarkImport
        pendingBenchmarkImport = null
        if (uri != null && scope != null) importBenchmark(uri, scope.first, scope.second)
    }
    private val createBenchmarkReport = registerForActivityResult(
        ActivityResultContracts.CreateDocument("application/json")
    ) { uri ->
        val snapshot = pendingBenchmarkExport
        pendingBenchmarkExport = null
        if (uri != null && snapshot != null) {
            runCatching {
                contentResolver.openOutputStream(uri)?.use { it.write(snapshot) }
                    ?: error("Impossible d'écrire le rapport.")
            }.onSuccess {
                Toast.makeText(this, "Rapport des réponses exporté.", Toast.LENGTH_SHORT).show()
            }.onFailure {
                Toast.makeText(this, "Échec de l'export du benchmark.", Toast.LENGTH_LONG).show()
            }
        }
    }
    private val createZip = registerForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        val files = pendingZipAttachments
        pendingZipAttachments = emptyList()
        if (uri != null && files.isNotEmpty()) {
            runCatching {
                contentResolver.openOutputStream(uri)?.use { stream ->
                    ZipOutputStream(stream).use { zip ->
                        val used = mutableSetOf<String>()
                        files.forEachIndexed { index, item ->
                            var name = item.fileName.replace(Regex("[^A-Za-z0-9._-]"), "_").ifBlank { "document_$index" }
                            val base = name.substringBeforeLast('.', name)
                            val extension = name.substringAfterLast('.', "")
                            var suffix = 1
                            while (!used.add(name.lowercase(Locale.ROOT))) {
                                name = if (extension.isBlank()) "${base}_${suffix++}" else "${base}_${suffix++}.$extension"
                            }
                            zip.putNextEntry(ZipEntry(name))
                            zip.write(item.bytes)
                            zip.closeEntry()
                        }
                    }
                } ?: error("Impossible d'écrire l'archive ZIP.")
            }.onSuccess { Toast.makeText(this, "Archive ZIP créée.", Toast.LENGTH_SHORT).show() }
                .onFailure { Toast.makeText(this, it.message ?: "Échec de création du ZIP.", Toast.LENGTH_LONG).show() }
        }
    }
    private val createPdf = registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        val text = pendingPdfText
        pendingPdfText = null
        if (uri != null && text != null) {
            runCatching { contentResolver.openOutputStream(uri)?.use { it.write(buildAnswerPdf(text)) } ?: error("Impossible d'écrire le PDF.") }
                .onSuccess { Toast.makeText(this, "PDF JURIS enregistré.", Toast.LENGTH_SHORT).show() }
                .onFailure { Toast.makeText(this, it.message ?: "Échec de la création du PDF.", Toast.LENGTH_LONG).show() }
        }
    }

    private var credentials: Credentials? = null
    private var authenticated by mutableStateOf(false)
    private var restoringSession by mutableStateOf(false)
    private var sessionRestoreFailed by mutableStateOf(false)
    private var loginInProgress by mutableStateOf(false)
    private var organizations by mutableStateOf<List<DikeviaOrganization>>(emptyList())
    private var selectedOrganizationId by mutableStateOf<String?>(null)
    private var publicService by mutableStateOf("FPT")
    private var employer by mutableStateOf("NATIONAL")
    private var employerDetails by mutableStateOf("")
    private var confirmLocalDocumentAiTransfer by mutableStateOf(false)
    private var conversationId: String? = null
    private var conversationEpoch: Long = 0L
    private fun answerWithClarification(answer: String, question: String?): String =
        if (question.isNullOrBlank() || answer.contains(question)) answer else "$answer\n\n$question"

    private val chatTranscript = mutableStateListOf<JurisChatMessage>()
    private var chatStatus by mutableStateOf("")
    private var sending by mutableStateOf(false)
    private var instancePreparation by mutableStateOf("")
    private var savedSessions by mutableStateOf<List<DikeviaInstanceSession>>(emptyList())
    private var chatHistory by mutableStateOf<List<DikeviaConversation>>(emptyList())
    private var loadingChatHistory by mutableStateOf(false)
    private var historyLoadGeneration = 0L
    private var sessionLoadGeneration = 0L
    private var savingSession by mutableStateOf(false)
    private var preparingInstance by mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The native Juris edition is dark; system bar icons must remain readable.
        // Administration retains its neutral system bars.
        if (BuildConfig.FLAVOR != "admin") {
            val dark = android.graphics.Color.rgb(5, 11, 23)
            window.decorView.setBackgroundColor(dark)
            WindowCompat.setDecorFitsSystemWindows(window, false)
            window.statusBarColor = dark
            window.navigationBarColor = dark
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                window.isStatusBarContrastEnforced = false
                window.isNavigationBarContrastEnforced = false
            }
            WindowCompat.getInsetsController(window, window.decorView).apply {
                isAppearanceLightStatusBars = false
                isAppearanceLightNavigationBars = false
            }
        }
        if (BuildConfig.FLAVOR != "admin") {
            employer = readTerritory(this, INSTALLATION_TERRITORY_SCOPE)?.knownEmployerCode() ?: "NATIONAL"
        }
        auth = Auth0NativeAuth(this, this)
        textToSpeech = TextToSpeech(this) { status -> if (status == TextToSpeech.SUCCESS) textToSpeech?.language = Locale.FRANCE }
        textToSpeech?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) { runOnUiThread { speaking = true } }
            override fun onDone(utteranceId: String?) { runOnUiThread { speaking = false } }
            @Deprecated("Deprecated by Android")
            override fun onError(utteranceId: String?) { runOnUiThread { speaking = false } }
        })

        restoreNativeSession()

        val administrationEdition = BuildConfig.FLAVOR == "admin"
        setContent {
            NativeHomeScreen(
                administrationEdition = administrationEdition,
                authenticated = authenticated,
                organizations = organizations,
                selectedOrganizationId = selectedOrganizationId,
                publicService = publicService,
                onPublicServiceChange = {
                    if (publicService != it) {
                        publicService = it
                        employer = "NATIONAL"
                        employerDetails = ""
                        conversationId = null
                        conversationEpoch += 1
                        sending = false
                        chatTranscript.clear()
                        chatStatus = "Versant modifié. Une nouvelle conversation sera ouverte."
                    }
                },
                employer = employer,
                onEmployerChange = {
                    if (employer != it) {
                        employer = it
                        conversationId = null
                        conversationEpoch += 1
                        sending = false
                        chatTranscript.clear()
                    }
                },
                employerDetails = employerDetails,
                onEmployerDetailsChange = {
                    employerDetails = it
                    conversationId = null
                    conversationEpoch += 1
                    sending = false
                    chatTranscript.clear()
                },
                confirmLocalDocumentAiTransfer = confirmLocalDocumentAiTransfer,
                onConfirmLocalDocumentAiTransferChange = { confirmLocalDocumentAiTransfer = it },
                onSelectOrganization = { organizationId ->
                    if (selectedOrganizationId != organizationId) {
                        benchmarkStopFlag.set(true)
                        benchmarkProgress = FptBenchmarkProgress()
                        benchmarkUserId = null
                        selectedOrganizationId = organizationId
                        savedSessions = emptyList()
                        chatHistory = emptyList()
                        loadingChatHistory = false
                        instancePreparation = ""
                        confirmLocalDocumentAiTransfer = false
                        historyLoadGeneration += 1
                        sessionLoadGeneration += 1
                        conversationId = null
                        conversationEpoch += 1
                        sending = false
                        chatTranscript.clear()
                        refreshInstanceSessions(organizationId)
                        credentials?.let { session ->
                            refreshChatHistory(organizationId, session)
                            refreshBenchmarkAccess(organizationId, session)
                        }
                        chatStatus = "Organisation changée. Une nouvelle conversation sera ouverte."
                    }
                },
                chatTranscript = chatTranscript.toList(),
                chatStatus = chatStatus,
                sending = sending,
                instancePreparation = instancePreparation,
                preparingInstance = preparingInstance,
                savedSessions = savedSessions,
                chatHistory = chatHistory,
                loadingChatHistory = loadingChatHistory,
                onRefreshChatHistory = { selectedOrganizationId?.let { refreshChatHistory(it) } },
                onOpenChatHistory = { openChatHistory(it) },
                onRestoreDossierChat = ::openChatHistory,
                onLoadDossier = ::loadLegalDossier,
                onDownloadDossierPdf = ::downloadDossierPdf,
                onSaveDossier = ::saveLegalDossier,
                onSearchLibrary = ::searchLegalLibrary,
                onDeleteChatHistory = ::deleteChatHistory,
                onNewChat = ::startNewChat,
                savingSession = savingSession,
                onSaveSession = ::saveInstanceSession,
                onRefreshSessions = { selectedOrganizationId?.let { refreshInstanceSessions(it) } },
                onPrepareInstance = ::prepareInstance,
                onSignIn = {
                    if (!restoringSession && !loginInProgress && !authenticated) {
                    loginInProgress = true
                    auth.login(
                        onSuccess = { signedIn ->
                            runOnUiThread {
                                loginInProgress = false
                                sessionRestoreFailed = false
                                credentials = signedIn
                                authenticated = true
                                if (signedIn.refreshToken.isNullOrBlank()) {
                                    Toast.makeText(this, "Auth0 n'a pas fourni de jeton de renouvellement. La session ne pourra pas être prolongée automatiquement.", Toast.LENGTH_LONG).show()
                                }
                                benchmarkStopFlag.set(true)
                                benchmarkProgress = FptBenchmarkProgress()
                                benchmarkUserId = null
                                chatHistory = emptyList()
                                savedSessions = emptyList()
                                instancePreparation = ""
                                confirmLocalDocumentAiTransfer = false
                                historyLoadGeneration += 1
                                sessionLoadGeneration += 1
                                sending = false
                                chatTranscript.clear()
                                conversationId = null
                                conversationEpoch += 1
                                chatStatus = "Connexion réussie. Chargement de vos organisations…"
                            }
                            loadOrganizations(signedIn)
                        },
                        onError = { message ->
                            runOnUiThread {
                                loginInProgress = false
                                chatStatus = message
                                Toast.makeText(this, message, Toast.LENGTH_LONG).show()
                            }
                        }
                    )
                    }
                },
                onSignOut = {
                    // Clear local credentials and sensitive UI immediately, even if the
                    // identity provider's browser logout cannot be completed.
                    auth.clearLocalSession()
                    clearPrivateNativeState()
                    auth.logout(
                        onComplete = {
                            runOnUiThread {
                                Toast.makeText(this, "Déconnexion effectuée.", Toast.LENGTH_SHORT).show()
                            }
                        },
                        onError = { message ->
                            runOnUiThread {
                                chatStatus = "Session locale effacée. Déconnexion distante non confirmée."
                                Toast.makeText(this, message, Toast.LENGTH_LONG).show()
                            }
                        }
                    )
                },
                onSendQuestion = ::sendQuestion,
                onReadAloud = ::readAloud,
                onStopReading = { textToSpeech?.stop(); speaking = false },
                isSpeaking = speaking,
                onExportPdf = ::exportAnswerPdf,
                onCreateZip = ::createAttachmentZip,
                benchmarkProgress = benchmarkProgress,
                benchmarkDataset = benchmarkDataset,
                onBenchmarkDatasetChange = ::selectBenchmarkDataset,
                onStartBenchmark = { startBenchmark() },
                onStartSolonBenchmark = { startBenchmarkRun(requestedMode = it) },
                onResumeBenchmark = ::startBenchmark,
                onStopBenchmark = ::stopBenchmark,
                onExportBenchmark = ::exportBenchmark,
                onImportBenchmark = ::openBenchmarkImport,
                onCompareBenchmarks = ::compareBenchmarks,
                onRetryOrganizations = { credentials?.let { loadOrganizations(it) } },
                restoringSession = restoringSession,
                loginInProgress = loginInProgress,
                sessionRestoreFailed = sessionRestoreFailed,
                onRetrySession = ::restoreNativeSession
            )
        }
        if (BuildConfig.FLAVOR != "admin") {
            queryEmbeddingRuntime = NativeQueryEmbeddingRuntime(this, BuildConfig.APP_URL)
        }
    }

    private fun restoreNativeSession() {
        if (restoringSession || loginInProgress || authenticated || isFinishing || isDestroyed) return
        restoringSession = true
        sessionRestoreFailed = false
        chatStatus = "Restauration de votre connexion…"
        auth.restore(
            onSuccess = { restored ->
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    restoringSession = false
                    credentials = restored
                    authenticated = true
                    chatStatus = "Restauration de votre espace…"
                    loadOrganizations(restored)
                }
            },
            onUnavailable = { hadStoredSession ->
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    restoringSession = false
                    sessionRestoreFailed = hadStoredSession
                    chatStatus = if (hadStoredSession) {
                        "Restauration momentanément impossible. Réessayez ou reconnectez-vous."
                    } else "Aucune session renouvelable disponible. Connectez-vous."
                }
            }
        )
    }

    private fun clearPrivateNativeState() {
        benchmarkStopFlag.set(true)
        benchmarkProgress = FptBenchmarkProgress()
        benchmarkUserId = null
        pendingBenchmarkExport = null
        pendingBenchmarkImport = null
        credentials = null
        authenticated = false
        organizations = emptyList()
        selectedOrganizationId = null
        savedSessions = emptyList()
        chatHistory = emptyList()
        loadingChatHistory = false
        historyLoadGeneration += 1
        sessionLoadGeneration += 1
        instancePreparation = ""
        preparingInstance = false
        savingSession = false
        confirmLocalDocumentAiTransfer = false
        pendingPdfText = null
        pendingZipAttachments = emptyList()
        conversationId = null
        conversationEpoch += 1
        chatTranscript.clear()
        sending = false
        chatStatus = ""
        textToSpeech?.stop()
        speaking = false
    }

    private fun resetConversationForContextChange() {
        conversationId = null
        conversationEpoch += 1
        sending = false
        chatTranscript.clear()
    }

    private fun loadOrganizations(session: Credentials) {
        io.execute {
            try {
                val result = api.organizations(session.accessToken, session.idToken)
                runOnUiThread {
                    if (!authenticated || credentials?.accessToken != session.accessToken) {
                        return@runOnUiThread
                    }
                    organizations = result
                    selectedOrganizationId = result.singleOrNull()?.id
                        ?: selectedOrganizationId?.takeIf { id -> result.any { it.id == id } }
                    selectedOrganizationId?.let {
                        refreshInstanceSessions(it, session)
                        refreshChatHistory(it, session)
                        refreshBenchmarkAccess(it, session)
                    }
                    chatStatus = when {
                        result.isEmpty() -> "Aucune organisation active n'est rattachée à ce compte. Contactez l'administrateur."
                        result.size > 1 && selectedOrganizationId == null -> "Sélectionnez l'organisation à utiliser."
                        else -> "Espace sécurisé prêt."
                    }
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (!authenticated || credentials?.accessToken != session.accessToken) {
                        return@runOnUiThread
                    }
                    organizations = emptyList()
                    selectedOrganizationId = null
                    chatStatus = error.message ?: "Impossible de charger vos organisations."
                }
            }
        }
    }


    private fun refreshInstanceSessions(organizationId: String, restored: Credentials? = credentials) {
        val session = restored ?: return
        val loadGeneration = ++sessionLoadGeneration
        io.execute {
            try {
                val result = api.listInstanceSessions(session.accessToken, session.idToken, organizationId)
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        sessionLoadGeneration == loadGeneration &&
                        credentials?.accessToken == session.accessToken
                    ) savedSessions = result
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        sessionLoadGeneration == loadGeneration &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        chatStatus = error.message ?: "Impossible de charger les dossiers de séance."
                    }
                }
            }
        }
    }

    private fun refreshChatHistory(organizationId: String, restored: Credentials? = credentials) {
        val session = restored ?: return
        val loadGeneration = ++historyLoadGeneration
        loadingChatHistory = true
        io.execute {
            try {
                val rows = api.listChatConversations(session.accessToken, session.idToken, organizationId)
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        historyLoadGeneration == loadGeneration &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        chatHistory = rows
                        loadingChatHistory = false
                    }
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        historyLoadGeneration == loadGeneration &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        loadingChatHistory = false
                        chatStatus = error.message ?: "Impossible de charger l'historique des discussions."
                    }
                }
            }
        }
    }

    private fun startNewChat() {
        // New union conversations are FPT; historical conversations keep their saved scope.
        publicService = "FPT"
        employer = readTerritory(this, INSTALLATION_TERRITORY_SCOPE)?.knownEmployerCode() ?: "NATIONAL"
        employerDetails = ""
        conversationId = null
        conversationEpoch += 1
        sending = false
        chatTranscript.clear()
        chatStatus = "Nouvelle discussion. Votre historique est conservé."
    }

    private suspend fun searchLegalLibrary(query: String, date: String?, caseLaw: Boolean): org.json.JSONObject {
        val session = credentials ?: error("Connexion requise.")
        val organizationId = selectedOrganizationId ?: error("Sélectionnez une organisation.")
        val result = withContext(Dispatchers.IO) {
            api.searchLegalLibrary(session.accessToken, session.idToken, organizationId, query, date, caseLaw)
        }
        if (!authenticated || selectedOrganizationId != organizationId ||
            credentials?.accessToken != session.accessToken
        ) throw CancellationException("Espace utilisateur modifié.")
        return result
    }

    private suspend fun saveLegalDossier(dossier: DikeviaLegalDossier, fields: Map<String, String>): DikeviaLegalDossier {
        val session = credentials ?: error("Connexion requise.")
        val organizationId = selectedOrganizationId ?: error("Sélectionnez une organisation.")
        val updated = withContext(Dispatchers.IO) {
            api.updateLegalDossier(session.accessToken, session.idToken, organizationId, dossier, fields)
        }
        if (!authenticated || selectedOrganizationId != organizationId ||
            credentials?.accessToken != session.accessToken
        ) throw CancellationException("Espace utilisateur modifié.")
        return updated
    }

    private suspend fun downloadDossierPdf(id: String): ByteArray {
        val session = credentials ?: error("Connexion requise.")
        val organizationId = selectedOrganizationId ?: error("Sélectionnez une organisation.")
        val bytes = withContext(Dispatchers.IO) {
            api.downloadLegalDossierPdf(session.accessToken, session.idToken, organizationId, id)
        }
        if (!authenticated || selectedOrganizationId != organizationId ||
            credentials?.accessToken != session.accessToken
        ) throw CancellationException("Espace utilisateur modifié.")
        return bytes
    }

    private suspend fun loadLegalDossier(id: String, create: Boolean): DikeviaLegalDossier? {
        val session = credentials ?: error("Connexion requise.")
        val organizationId = selectedOrganizationId ?: error("Sélectionnez une organisation.")
        val dossier = withContext(Dispatchers.IO) {
            api.loadLegalDossier(session.accessToken, session.idToken, organizationId, id, create)
        }
        if (!authenticated || selectedOrganizationId != organizationId ||
            credentials?.accessToken != session.accessToken
        ) throw CancellationException("Espace utilisateur modifié.")
        return dossier
    }

    private fun openChatHistory(item: DikeviaConversation, onRestored: () -> Unit = {}) {
        val session = credentials ?: return
        val organizationId = selectedOrganizationId ?: return
        // Every navigation action invalidates older pending restores and turns.
        val restoreEpoch = ++conversationEpoch
        sending = true
        chatStatus = "Restauration de la discussion…"
        io.execute {
            try {
                val messages = api.getChatMessages(session.accessToken, session.idToken, organizationId, item.id)
                runOnUiThread {
                    if (selectedOrganizationId != organizationId ||
                        credentials?.accessToken != session.accessToken ||
                        conversationEpoch != restoreEpoch
                    ) return@runOnUiThread
                    conversationId = item.id
                    conversationEpoch += 1
                    publicService = item.publicService
                    chatTranscript.clear()
                    messages.forEach {
                        chatTranscript.add(JurisChatMessage(
                            it.role, answerWithClarification(it.content, it.clarificationQuestion), it.sources
                        ))
                    }
                    sending = false
                    chatStatus = "Discussion restaurée. Vous pouvez reprendre."
                    onRestored()
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId != organizationId ||
                        credentials?.accessToken != session.accessToken ||
                        conversationEpoch != restoreEpoch
                    ) return@runOnUiThread
                    sending = false
                    chatStatus = error.message ?: "Impossible de restaurer cette discussion."
                }
            }
        }
    }

    private fun deleteChatHistory(item: DikeviaConversation) {
        val session = credentials ?: return
        val organizationId = selectedOrganizationId ?: return
        io.execute {
            try {
                api.deleteChatConversation(session.accessToken, session.idToken, organizationId, item.id)
                runOnUiThread {
                    if (selectedOrganizationId != organizationId ||
                        credentials?.accessToken != session.accessToken
                    ) return@runOnUiThread
                    chatHistory = chatHistory.filterNot { it.id == item.id }
                    if (conversationId == item.id) {
                        conversationId = null
                        conversationEpoch += 1
                        chatTranscript.clear()
                    }
                    chatStatus = "Discussion supprimée."
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        credentials?.accessToken == session.accessToken
                    ) chatStatus = error.message ?: "La suppression a échoué."
                }
            }
        }
    }

    private fun saveInstanceSession(instance: String, title: String, meetingDate: String, minutes: String, rawPreparation: String) {
        if (BuildConfig.FLAVOR == "admin") return
        val session = credentials
        val organizationId = selectedOrganizationId
        if (session == null || organizationId == null) {
            chatStatus = "Authentifiez-vous et sélectionnez une organisation avant d'enregistrer une séance."
            return
        }
        val preparation = runCatching { org.json.JSONObject(rawPreparation) }.getOrNull()
        val expectedInstance = if (instance == "F3SCT") "FS" else instance
        if (preparation == null || preparation.optString("instance") != expectedInstance) {
            chatStatus = "Le dossier ne correspond pas à l'instance sélectionnée. Relancez sa préparation."
            return
        }
        savingSession = true
        chatStatus = "Enregistrement du dossier de séance…"
        io.execute {
            try {
                val created = api.createInstanceSession(
                    session.accessToken, session.idToken, organizationId,
                    instance, title, meetingDate.ifBlank { null }, preparation, minutes
                )
                runOnUiThread {
                    savingSession = false
                    if (selectedOrganizationId == organizationId &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        savedSessions = listOf(created) + savedSessions.filterNot { it.id == created.id }
                        chatStatus = "Séance enregistrée. Tu peux la retrouver dans tes dossiers."
                    }
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        savingSession = false
                        chatStatus = error.message ?: "L'enregistrement de la séance a échoué."
                    }
                }
            }
        }
    }

    private fun prepareInstance(instance: String, objet: String, meetingDate: String?) {
        if (BuildConfig.FLAVOR == "admin") return
        val session = credentials
        val organizationId = selectedOrganizationId
        if (session == null || organizationId == null) {
            chatStatus = "Authentifiez-vous et sélectionnez une organisation avant de préparer une instance."
            return
        }
        preparingInstance = true
        instancePreparation = ""
        chatStatus = "Préparation de l'ordre du jour $instance et recherche des sources juridiques…"
        io.execute {
            try {
                // The backend's canonical instance key is FS; keep the public F3SCT label in the Android UI.
                val backendInstance = if (instance.equals("F3SCT", ignoreCase = true)) "FS" else instance
                val result = api.prepareInstance(
                    session.accessToken,
                    session.idToken,
                    organizationId,
                    backendInstance,
                    objet,
                    meetingDate
                )
                runOnUiThread {
                    if (selectedOrganizationId != organizationId ||
                        credentials?.accessToken != session.accessToken
                    ) return@runOnUiThread
                    preparingInstance = false
                    instancePreparation = result
                    chatStatus = "Préparation terminée. Les pistes et sources doivent être vérifiées avant la séance."
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        preparingInstance = false
                        chatStatus = error.message ?: "La préparation de l'instance a échoué."
                    }
                }
            }
        }
    }

    private fun sendQuestion(question: String, attachments: List<JurisChatAttachment>) {
        if (benchmarkProgress.running) {
            chatStatus = "Benchmark FPT en cours. Arrêtez-le avant d'ouvrir une nouvelle recherche."
            return
        }
        if (BuildConfig.FLAVOR == "admin") {
            chatStatus = "L'application Administration ne donne pas accès à JURIS."
            return
        }
        val session = credentials
        val organizationId = selectedOrganizationId
        val selectedVersant = publicService
        val selectedEmployer = if (selectedVersant == "FPT") employer else employerDetails.trim().ifBlank { "NATIONAL" }
        val allowLocalAiTransfer = confirmLocalDocumentAiTransfer
        val conversationAtSend = conversationId
        val conversationEpochAtSend = conversationEpoch
        if (attachments.isNotEmpty() && !allowLocalAiTransfer) {
            chatStatus = "Pour analyser ces pièces, confirmez d'abord leur transfert au service IA dans le champ de consentement."
            return
        }
        confirmLocalDocumentAiTransfer = false
        if (session == null || organizationId == null) {
            chatStatus = "Authentifiez-vous et sélectionnez une organisation avant d'interroger JURIS."
            return
        }
        chatTranscript.add(JurisChatMessage("user", buildString {
            append(question.trim())
            if (attachments.isNotEmpty()) append("\n\nPièces jointes : ").append(attachments.joinToString(", ") { it.fileName })
        }))
        chatStatus = if (attachments.isEmpty()) "JURIS analyse votre question et vérifie les sources…" else "JURIS prépare la lecture de vos pièces jointes…"
        sending = true
        io.execute {
            try {
                var enrichedQuestion = question.trim()
                if (attachments.isNotEmpty()) {
                    val extracted = attachments.map { attachment ->
                        api.uploadChatAttachment(
                            session.accessToken,
                            session.idToken,
                            attachment.fileName,
                            attachment.mimeType,
                            attachment.bytes
                        )
                    }.joinToString("\n\n").take(60_000)
                    enrichedQuestion += "\n\nPIÈCES JOINTES TRANSMISES ET TEXTE EXTRAIT :\n$extracted\n\nAnalyse ces pièces dans le cadre de ma question. Distingue les éléments lisibles des éléments non extraits. N'invente pas le contenu des fichiers."
                }
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        publicService == selectedVersant &&
                        conversationEpoch == conversationEpochAtSend &&
                        credentials?.accessToken == session.accessToken
                    ) chatStatus = "Préparation de la recherche sémantique sur cet appareil (premier chargement possible)…"
                }
                val queryEmbedding = queryEmbeddingRuntime?.embedBlocking(question.trim())
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        publicService == selectedVersant &&
                        conversationEpoch == conversationEpochAtSend &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        chatStatus = if (queryEmbedding != null) {
                            "Recherche juridique lexicale et vectorielle en cours…"
                        } else {
                            "Moteur sémantique indisponible : recherche lexicale de secours…"
                        }
                    }
                }
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        publicService == selectedVersant &&
                        conversationEpoch == conversationEpochAtSend &&
                        credentials?.accessToken == session.accessToken
                    ) chatStatus = "JURIS traite les éléments et vérifie les sources…"
                }
                val answer = api.ask(
                    session.accessToken,
                    session.idToken,
                    organizationId,
                    enrichedQuestion,
                    selectedVersant,
                    selectedEmployer,
                    allowLocalAiTransfer,
                    conversationAtSend,
                    queryEmbedding = queryEmbedding
                )
                runOnUiThread {
                    if (selectedOrganizationId != organizationId ||
                        publicService != selectedVersant ||
                        conversationEpoch != conversationEpochAtSend ||
                        credentials?.accessToken != session.accessToken
                    ) return@runOnUiThread
                    sending = false
                    conversationId = answer.conversationId
                    chatTranscript.add(JurisChatMessage(
                        "assistant",
                        answerWithClarification(answer.answer, answer.clarificationQuestion),
                        answer.sources
                    ))
                    chatStatus = if (answer.verificationStatus == "CONDITIONNEL") {
                        "Statut de vérification : sous condition"
                    } else {
                        "Statut de vérification : ${answer.verificationStatus}"
                    }
                    refreshChatHistory(organizationId, session)
                }
            } catch (error: Exception) {
                runOnUiThread {
                    if (selectedOrganizationId == organizationId &&
                        publicService == selectedVersant &&
                        conversationEpoch == conversationEpochAtSend &&
                        credentials?.accessToken == session.accessToken
                    ) {
                        sending = false
                        val message = error.message ?: "Le service JURIS est momentanément indisponible."
                        chatTranscript.add(JurisChatMessage("assistant", "La demande n'a pas pu être traitée : $message"))
                        chatStatus = message
                    }
                }
            }
        }
    }

    private fun selectBenchmarkDataset(dataset: FptBenchmarkDataset) {
        if (dataset == benchmarkDataset || benchmarkProgress.running ||
            pendingBenchmarkExport != null || pendingBenchmarkImport != null || !authenticated
        ) return
        val organizationId = selectedOrganizationId ?: return
        val session = credentials ?: return
        benchmarkDataset = dataset
        benchmarkProgress = FptBenchmarkProgress(total = dataset.total)
        refreshBenchmarkAccess(organizationId, session)
    }

    private fun refreshBenchmarkAccess(
        organizationId: String, session: Credentials? = credentials
    ) {
        if (BuildConfig.FLAVOR == "admin") return
        val signedIn = session ?: return
        val dataset = benchmarkDataset
        val benchmarkStore = this.benchmarkStore
        io.execute {
            val userId = runCatching {
                api.verifiedFounderBenchmarkUser(
                    signedIn.accessToken, signedIn.idToken, organizationId
                )
            }.getOrNull()
            val history = userId?.let { runCatching { benchmarkStore.history(it, organizationId) } }
            runOnUiThread {
                if (!authenticated || selectedOrganizationId != organizationId ||
                    credentials?.accessToken != signedIn.accessToken ||
                    benchmarkProgress.running || benchmarkDataset != dataset
                ) return@runOnUiThread
                benchmarkUserId = userId
                benchmarkProgress = FptBenchmarkProgress(
                    available = userId != null,
                    total = dataset.total,
                    campaigns = history?.getOrNull().orEmpty(),
                    message = if (history?.isFailure == true) "Impossible de lire l'historique des campagnes." else ""
                )
            }
        }
    }

    private fun startBenchmark(resumeCampaignId: String? = null) {
        startBenchmarkRun(resumeCampaignId, FptBenchmarkMode.OFF)
    }

    private fun startBenchmarkRun(resumeCampaignId: String? = null, requestedMode: FptBenchmarkMode) {
        if (BuildConfig.FLAVOR == "admin" || !benchmarkProgress.available ||
            benchmarkProgress.running || sending || preparingInstance
        ) return
        val session = credentials ?: return
        val organizationId = selectedOrganizationId ?: return
        val userId = benchmarkUserId ?: return
        val dataset = benchmarkDataset
        val benchmarkStore = this.benchmarkStore
        if (dataset == FptBenchmarkDataset.GEMINI_30 && requestedMode != FptBenchmarkMode.OFF) return
        val currentRuntime = queryEmbeddingRuntime
        val benchmarkRuntime = if (currentRuntime == null || currentRuntime.needsRestart) {
            currentRuntime?.dispose()
            NativeQueryEmbeddingRuntime(this, BuildConfig.APP_URL).also { queryEmbeddingRuntime = it }
        } else {
            currentRuntime
        }
        benchmarkStopFlag.set(true)
        val stopRequested = AtomicBoolean(false)
        benchmarkStopFlag = stopRequested
        benchmarkProgress = benchmarkProgress.copy(
            running = true,
            completed = 0,
            comparison = null,
            message = "Contrôle des droits fondateur et du quota de l'organisation…"
        )
        fun sameSession() = authenticated && selectedOrganizationId == organizationId &&
            credentials?.accessToken == session.accessToken && benchmarkUserId == userId &&
            benchmarkStopFlag === stopRequested && benchmarkDataset == dataset

        io.execute {
            var outcome = "Benchmark interrompu. Les réponses recueillies sont conservées."
            var completed = 0
            var pairForComparison: Pair<String, String>? = null
            try {
                val verifiedUser = api.verifiedFounderBenchmarkUser(
                    session.accessToken, session.idToken, organizationId
                )
                require(verifiedUser == userId) {
                    "Le benchmark nécessite l'accès fondateur gratuit sur cette organisation."
                }
                if (!sameSession() || stopRequested.get()) return@execute
                val allCases = benchmarkStore.questions()
                val existing = resumeCampaignId?.let { id ->
                    val history = benchmarkStore.history(userId, organizationId)
                    val selected = history.single { it.id == id }
                    val pairId = selected.solonPairId
                    if (pairId == null) listOf(selected) else history.filter { it.solonPairId == pairId }
                }.orEmpty()
                val modes = if (existing.isEmpty()) requestedMode.campaignModes() else existing.map { it.solonMode }
                require(modes.distinct().size == modes.size)
                if (dataset == FptBenchmarkDataset.GEMINI_30) require(modes == listOf(FptBenchmarkMode.OFF))
                val existingRows = existing.associate { it.solonMode to
                    benchmarkStore.readAnswers(userId, organizationId, it.id) }
                val finishedByMode = modes.associateWith { mode ->
                    existingRows[mode].orEmpty().map { it.getString("id") }.toMutableSet()
                }
                val previousRevisions = existingRows.filterKeys { it != FptBenchmarkMode.CLASSIC }
                    .values.flatten().map { it.optString("revision") }.distinct()
                require(previousRevisions.size <= 1 && previousRevisions.all { it.matches(Regex("[a-f0-9]{40}")) })
                var expectedRevision = previousRevisions.singleOrNull()
                val total = allCases.size * modes.size
                completed = finishedByMode.values.sumOf { it.size }
                val initialCount = completed
                runOnUiThread {
                    if (sameSession()) benchmarkProgress = benchmarkProgress.copy(
                        completed = initialCount, total = total,
                        message = "Autotest local MiniLM en cours… Le premier chargement peut prendre jusqu’à 3 minutes.",
                    )
                }
                if (completed < total) {
                    val probe = benchmarkRuntime.benchmarkPreflight()
                    if (stopRequested.get() || !sameSession()) return@execute
                    if (probe.vector == null) {
                        val code = probe.failureCode ?: probe.status
                        val browser = probe.webViewMajor?.let { ", WebView $it" }.orEmpty()
                        val message = "Autotest MiniLM échoué ($code$browser). Aucune question juridique envoyée."
                        outcome = message
                        runOnUiThread {
                            if (sameSession()) {
                                Toast.makeText(this, message, Toast.LENGTH_LONG).show()
                            }
                        }
                        return@execute
                    }
                }
                val pairId = if (modes.size == 2) java.util.UUID.randomUUID().toString() else null
                val campaignIds = if (existing.isEmpty()) modes.associateWith { mode ->
                    benchmarkStore.createCampaign(userId, organizationId, mode, pairId)
                } else existing.associate { it.solonMode to it.id }
                if (campaignIds.keys == setOf(FptBenchmarkMode.OFF, FptBenchmarkMode.ON)) {
                    pairForComparison = campaignIds.getValue(FptBenchmarkMode.OFF) to campaignIds.getValue(FptBenchmarkMode.ON)
                }
                val tasks = allCases.flatMapIndexed { index, case ->
                    FptBenchmarkMode.ordered(modes, index).map { mode -> case to mode }
                }
                for ((case, mode) in tasks) {
                    val campaignId = campaignIds.getValue(mode)
                    val finished = finishedByMode.getValue(mode)
                    if (stopRequested.get() || !sameSession()) {
                        outcome = "Arrêt demandé. Reprise possible sur les questions restantes."
                        break
                    }
                    if (case.id in finished) continue
                    val progress = completed
                    runOnUiThread {
                        if (sameSession()) benchmarkProgress = benchmarkProgress.copy(
                            completed = progress,
                            message = "Juris répond à ${case.id} · ${mode.name} (${progress + 1}/$total)…"
                        )
                    }
                    val started = SystemClock.elapsedRealtime()
                    // Use the identical local semantic encoder as normal chat.
                    // Do not mix a client-side lexical fallback into a hybrid campaign.
                    val embeddingAttempt = benchmarkRuntime.embedWithDiagnostics(case.question)
                    val benchmarkEmbedding = embeddingAttempt?.vector
                    if (stopRequested.get() || !sameSession()) {
                        outcome = "Arrêt demandé avant l'appel à Juris."
                        break
                    }
                    if (benchmarkEmbedding == null) {
                        val code = embeddingAttempt.failureCode ?: embeddingAttempt.status
                        outcome = "MiniLM indisponible ($code). Campagne interrompue, reprise possible."
                        break
                    }
                    val response = try {
                        api.askBenchmark(
                            session.accessToken, session.idToken, organizationId,
                            case.question, queryEmbedding = benchmarkEmbedding, solonMode = mode
                        )
                    } catch (error: Exception) {
                        if (sameSession() && (error is SocketTimeoutException ||
                                error is DikeviaApiException && error.statusCode in setOf(408, 504))
                        ) benchmarkStore.recordClientTimeout(
                            userId, organizationId, campaignId, case, SystemClock.elapsedRealtime() - started
                        )
                        throw error
                    }
                    if (mode != FptBenchmarkMode.CLASSIC) {
                        val revision = response.optString("revision")
                        if (!revision.matches(Regex("[a-f0-9]{40}")) ||
                            (expectedRevision != null && revision != expectedRevision)) {
                            outcome = "Révision serveur différente ou inconnue. Lancez une nouvelle campagne pour une comparaison valide."
                            break
                        }
                        expectedRevision = revision
                        if (response.optJSONObject("solon_benchmark")?.optString("mode") != mode.name) {
                            outcome = "Mode Solon non confirmé par le serveur. Campagne interrompue."
                            break
                        }
                    }
                    // Preserve the actual retrieval path used in the test:
                    // a benchmark must not silently count lexical fallback as
                    // a successful hybrid retrieval.
                    response.put("embedding_diagnostics", embeddingAttempt.diagnostics())
                    response.put("benchmark_retrieval_mode", "HYBRID_REQUESTED")
                    // A logout or organisation switch invalidates all further
                    // local writes, even if an in-flight API call just finished.
                    if (!sameSession()) {
                        outcome = "La session a changé avant l'enregistrement de la réponse."
                        break
                    }
                    benchmarkStore.record(
                        userId, organizationId, campaignId, case, response,
                        SystemClock.elapsedRealtime() - started
                    )
                    finished.add(case.id)
                    completed = finishedByMode.values.sumOf { it.size }
                    val savedCount = completed
                    runOnUiThread {
                        if (sameSession()) benchmarkProgress = benchmarkProgress.copy(
                            completed = savedCount,
                            message = "${case.id} · ${mode.name} enregistrée. ${total - savedCount} réponses restantes."
                        )
                    }
                    // Every benchmark request starts a fresh, dedicated
                    // conversation. Remove that one only after its full answer
                    // and citations are durably saved on the device.
                    val generatedConversationId = response.optString("conversation_id")
                    if (generatedConversationId.isNotBlank() &&
                        generatedConversationId != conversationId &&
                        runCatching { java.util.UUID.fromString(generatedConversationId) }.isSuccess
                    ) {
                        runCatching {
                            api.deleteChatConversation(
                                session.accessToken, session.idToken,
                                organizationId, generatedConversationId
                            )
                        }
                    }
                    if (mode == FptBenchmarkMode.ON &&
                        response.optJSONObject("solon_benchmark")?.optString("status") == "WORKER_OFFLINE") {
                        outcome = "Worker Solon hors ligne. Réponse conservée ; relancez Termux puis reprenez."
                        break
                    }
                    // Pace calls even if a future API version returns instantly.
                    if (completed < total && !stopRequested.get()) {
                        Thread.sleep(2_000)
                    }
                }
                if (completed == total) {
                    outcome = "$total réponses recueillies. Exportez-les pour leur validation juridique."
                }
            } catch (error: DikeviaApiException) {
                outcome = when (error.statusCode) {
                    401, 403 -> "Session expirée ou accès refusé. Reconnectez-vous puis reprenez."
                    402, 429 -> "Quota atteint : arrêt automatique sans nouvel appel. Reprenez lorsque le quota est disponible."
                    408, 504 -> "Délai de la requête dépassé. La campagne peut être reprise."
                    else -> "Erreur HTTP ${error.statusCode} : arrêt automatique, reprise possible."
                }
            } catch (_: SocketTimeoutException) {
                outcome = "Délai de connexion ou de réponse dépassé. La campagne peut être reprise."
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                outcome = "Exécution interrompue. Résultats déjà enregistrés conservés."
            } catch (_: Exception) {
                outcome = "Erreur de collecte : aucun score juridique n'est calculé. Reprise possible."
            } finally {
                val history = if (sameSession()) runCatching { benchmarkStore.history(userId, organizationId) }.getOrNull() else null
                val comparison = if (sameSession()) pairForComparison?.let { (off, on) ->
                    runCatching { benchmarkStore.compare(userId, organizationId, off, on) }.getOrNull()
                } else null
                val finalMessage = outcome
                val finalCompleted = completed
                runOnUiThread {
                    if (sameSession()) benchmarkProgress = benchmarkProgress.copy(
                        running = false,
                        completed = finalCompleted,
                        message = finalMessage,
                        campaigns = history ?: benchmarkProgress.campaigns,
                        comparison = comparison,
                    )
                }
            }
        }
    }

    private fun stopBenchmark() {
        benchmarkStopFlag.set(true)
        if (benchmarkProgress.running) {
            benchmarkProgress = benchmarkProgress.copy(
                message = "Arrêt demandé : Juris termine la requête en cours."
            )
        }
    }

    private fun exportBenchmark(campaignId: String) {
        if (benchmarkProgress.running || !benchmarkProgress.available || pendingBenchmarkExport != null) return
        val userId = benchmarkUserId ?: return
        val organizationId = selectedOrganizationId ?: return
        val session = credentials ?: return
        val dataset = benchmarkDataset
        val benchmarkStore = this.benchmarkStore
        io.execute {
            val report = runCatching { benchmarkStore.export(userId, organizationId, campaignId) }
            runOnUiThread {
                if (selectedOrganizationId != organizationId || benchmarkUserId != userId ||
                    credentials?.accessToken != session.accessToken || pendingBenchmarkExport != null || benchmarkDataset != dataset
                ) return@runOnUiThread
                report.onSuccess {
                    pendingBenchmarkExport = it
                    createBenchmarkReport.launch("dikevia-benchmark-${dataset.benchmarkId}-$campaignId.json")
                }.onFailure {
                    Toast.makeText(this, "Échec de préparation du rapport.", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun compareBenchmarks(referenceId: String, candidateId: String) {
        if (benchmarkProgress.running || !benchmarkProgress.available) return
        val userId = benchmarkUserId ?: return
        val organizationId = selectedOrganizationId ?: return
        val session = credentials ?: return
        val dataset = benchmarkDataset
        val benchmarkStore = this.benchmarkStore
        io.execute {
            val comparison = runCatching { benchmarkStore.compare(userId, organizationId, referenceId, candidateId) }
            runOnUiThread {
                if (selectedOrganizationId != organizationId || benchmarkUserId != userId ||
                    credentials?.accessToken != session.accessToken || benchmarkProgress.running || benchmarkDataset != dataset
                ) return@runOnUiThread
                benchmarkProgress = benchmarkProgress.copy(
                    comparison = comparison.getOrNull(),
                    message = if (comparison.isFailure) "Impossible de comparer ces campagnes." else "",
                )
            }
        }
    }

    private fun openBenchmarkImport() {
        if (!benchmarkProgress.available || benchmarkProgress.running || pendingBenchmarkImport != null) return
        val userId = benchmarkUserId ?: return
        val organizationId = selectedOrganizationId ?: return
        pendingBenchmarkImport = userId to organizationId
        openBenchmarkReport.launch(arrayOf("application/json"))
    }

    private fun importBenchmark(uri: android.net.Uri, userId: String, organizationId: String) {
        val session = credentials ?: return
        val dataset = benchmarkDataset
        val benchmarkStore = this.benchmarkStore
        fun sameSession() = benchmarkUserId == userId && selectedOrganizationId == organizationId &&
            credentials?.accessToken == session.accessToken && benchmarkDataset == dataset
        if (!sameSession() || benchmarkProgress.running) return
        io.execute {
            val result = runCatching {
                val json = contentResolver.openInputStream(uri)?.use { input ->
                    val output = java.io.ByteArrayOutputStream()
                    val buffer = ByteArray(8192)
                    while (true) {
                        val read = input.read(buffer)
                        if (read < 0) break
                        require(output.size() + read <= 32 * 1024 * 1024)
                        output.write(buffer, 0, read)
                    }
                    org.json.JSONObject(output.toString("UTF-8"))
                } ?: error("Fichier inaccessible.")
                require(sameSession())
                benchmarkStore.importReport(userId, organizationId, json)
                benchmarkStore.history(userId, organizationId)
            }
            runOnUiThread {
                if (!sameSession()) return@runOnUiThread
                benchmarkProgress = benchmarkProgress.copy(
                    campaigns = result.getOrNull() ?: benchmarkProgress.campaigns,
                    message = if (result.isSuccess) "Campagne importée dans l'historique."
                        else "Impossible d'importer cet export du benchmark FPT.",
                )
            }
        }
    }

    private fun readAloud(text: String) {
        val engine = textToSpeech
        if (engine == null) {
            Toast.makeText(this, "La synthèse vocale n'est pas encore prête.", Toast.LENGTH_SHORT).show()
            return
        }
        val result = engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "juris-answer")
        if (result == TextToSpeech.ERROR) {
            Toast.makeText(this, "La lecture vocale n'a pas pu démarrer.", Toast.LENGTH_SHORT).show()
        } else speaking = true
    }

    private fun createAttachmentZip(attachments: List<JurisChatAttachment>) {
        if (attachments.isEmpty()) return
        pendingZipAttachments = attachments
        createZip.launch("JURIS-pieces-jointes.zip")
    }

    private fun exportAnswerPdf(text: String) {
        pendingPdfText = text
        createPdf.launch("JURIS-reponse.pdf")
    }

    private fun buildAnswerPdf(text: String): ByteArray {
        val document = PdfDocument()
        val pageWidth = 595
        val pageHeight = 842
        val margin = 48f
        val bodyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = android.graphics.Color.rgb(23, 40, 59)
            textSize = 11f
            typeface = Typeface.create("sans-serif", Typeface.NORMAL)
        }
        val titlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = android.graphics.Color.rgb(23, 40, 59)
            textSize = 22f
            typeface = Typeface.create("sans-serif", Typeface.BOLD)
        }
        val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = android.graphics.Color.rgb(40, 127, 189)
            textSize = 9f
            typeface = Typeface.create("sans-serif", Typeface.BOLD)
        }
        val maxWidth = pageWidth - margin * 2
        val lines = mutableListOf<String>()
        text.replace("\r", "").split("\n").forEach { paragraph ->
            if (paragraph.isBlank()) lines.add("")
            else {
                var current = ""
                paragraph.split(Regex("\\s+")).forEach { word ->
                    val candidate = if (current.isEmpty()) word else "$current $word"
                    if (bodyPaint.measureText(candidate) <= maxWidth) current = candidate
                    else {
                        if (current.isNotEmpty()) lines.add(current)
                        current = word
                    }
                }
                if (current.isNotEmpty()) lines.add(current)
            }
        }
        var pageNumber = 1
        var page = document.startPage(PdfDocument.PageInfo.Builder(pageWidth, pageHeight, pageNumber).create())
        var y = 64f
        page.canvas.drawText("JURIS", margin, y, titlePaint)
        y += 22f
        val date = java.text.SimpleDateFormat("dd/MM/yyyy", Locale.FRANCE).format(java.util.Date())
        page.canvas.drawText("Réponse de votre assistant juridique — $date", margin, y, labelPaint)
        y += 30f
        lines.forEach { line ->
            if (y > pageHeight - 55f) {
                page.canvas.drawText("Dikévia · JURIS", margin, pageHeight - 28f, labelPaint)
                document.finishPage(page)
                pageNumber += 1
                page = document.startPage(PdfDocument.PageInfo.Builder(pageWidth, pageHeight, pageNumber).create())
                y = 58f
            }
            if (line.isNotEmpty()) page.canvas.drawText(line, margin, y, bodyPaint)
            y += 17f
        }
        page.canvas.drawText("Dikévia · JURIS", margin, pageHeight - 28f, labelPaint)
        document.finishPage(page)
        val output = java.io.ByteArrayOutputStream()
        document.writeTo(output)
        document.close()
        return output.toByteArray()
    }

    private var lastLocalModelLaunch = -60_000L
    private var localModelPermissionInFlight = false
    private val localModelPermission = "com.termux.permission.RUN_COMMAND"
    private val localModelPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        localModelPermissionInFlight = false
        if (granted && !isFinishing && !isDestroyed) launchLocalModels()
    }

    override fun onResume() {
        super.onResume()
        if (!BuildConfig.DEBUG || BuildConfig.FLAVOR != "standard" || BuildConfig.PHONE_LOCAL_BACKEND) return
        if (checkSelfPermission(localModelPermission) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED) {
            launchLocalModels()
            return
        }
        // Only prompt if this installed Termux actually declares the permission.
        val permission = runCatching { packageManager.getPermissionInfo(localModelPermission, 0) }.getOrNull()
        if (permission?.packageName != "com.termux") return
        val prefs = getSharedPreferences("local_model_host", MODE_PRIVATE)
        if (localModelPermissionInFlight || prefs.getBoolean("permission_explained", false)) return
        localModelPermissionInFlight = true
        android.app.AlertDialog.Builder(this)
            .setTitle("Activer Gemma et Solon sur cet appareil ?")
            .setMessage("Sur le téléphone qui héberge les modèles, Dikévia peut demander à Termux de démarrer le superviseur local. Cette autorisation permet à Dikévia d’exécuter des commandes dans Termux. Accordez-la uniquement sur votre appareil de confiance. Vous pouvez refuser : Juris reste utilisable.")
            .setPositiveButton("Activer") { _, _ ->
                prefs.edit().putBoolean("permission_explained", true).apply()
                localModelPermissionLauncher.launch(localModelPermission)
            }
            .setNegativeButton("Pas maintenant") { _, _ ->
                prefs.edit().putBoolean("permission_explained", true).apply()
                localModelPermissionInFlight = false
            }
            .setOnCancelListener { localModelPermissionInFlight = false }
            .show()
    }

    private fun launchLocalModels() {
        if (!BuildConfig.DEBUG || BuildConfig.FLAVOR != "standard" || BuildConfig.PHONE_LOCAL_BACKEND) return
        if (checkSelfPermission(localModelPermission) !=
            android.content.pm.PackageManager.PERMISSION_GRANTED) return
        val now = SystemClock.elapsedRealtime()
        if (now - lastLocalModelLaunch < 30_000L) return
        lastLocalModelLaunch = now
        // Fixed local command only: no user text, server data or credentials.
        val command = android.content.Intent("com.termux.RUN_COMMAND").apply {
            setClassName("com.termux", "com.termux.app.RunCommandService")
            putExtra("com.termux.RUN_COMMAND_PATH", "/data/data/com.termux/files/usr/bin/proot-distro")
            putExtra("com.termux.RUN_COMMAND_ARGUMENTS", arrayOf(
                "login", "debian", "--", "bash", "-lc",
                "cd ~/juris-engine && exec .venv-solon/bin/python phone_models_supervisor.py"
            ))
            putExtra("com.termux.RUN_COMMAND_WORKDIR", "/data/data/com.termux/files/home")
            putExtra("com.termux.RUN_COMMAND_BACKGROUND", true)
        }
        runCatching { startService(command) }.onFailure {
            // Local model startup must never prevent access to the legal app.
            android.util.Log.w("DikeviaLocalModels", "Termux launch unavailable")
        }
    }

    override fun onDestroy() {
        benchmarkStopFlag.set(true)
        textToSpeech?.stop()
        textToSpeech?.shutdown()
        queryEmbeddingRuntime?.dispose()
        io.shutdown()
        super.onDestroy()
    }
}
