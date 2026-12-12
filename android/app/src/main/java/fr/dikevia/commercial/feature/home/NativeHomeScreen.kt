package fr.dikevia.commercial.feature.home

import android.content.Intent
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.File
import android.provider.OpenableColumns
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.rememberDrawerState
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import androidx.compose.material3.FilterChip
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import fr.dikevia.commercial.designsystem.InteractiveJurisOrb
import fr.dikevia.commercial.designsystem.JurisOrbState
import fr.dikevia.commercial.core.api.DikeviaChatSource
import fr.dikevia.commercial.core.api.DikeviaOrganization
import fr.dikevia.commercial.core.api.DikeviaInstanceSession
import fr.dikevia.commercial.core.api.DikeviaConversation
import fr.dikevia.commercial.core.api.DikeviaLegalDossier
import fr.dikevia.commercial.core.benchmark.FptBenchmarkProgress
import fr.dikevia.commercial.core.benchmark.FptBenchmarkMetrics
import fr.dikevia.commercial.core.benchmark.FptBenchmarkMode
import fr.dikevia.commercial.core.benchmark.FptBenchmarkDataset
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import org.json.JSONObject
import org.json.JSONArray

private val Glacier = Color(0xFFF3F7FB)
private val Navy = Color(0xFF17283B)
private val SteelBlue = Color(0xFF287FBD)
private val Border = Color(0xFFDCE6F0)

private data class InstanceCard(val acronym: String, val title: String, val description: String)

data class JurisChatMessage(
    val role: String,
    val content: String,
    val sources: List<DikeviaChatSource> = emptyList()
)
data class JurisChatAttachment(val fileName: String, val mimeType: String, val bytes: ByteArray)

private fun isSupportedChatAttachment(name: String): Boolean =
    name.substringAfterLast('.', "").lowercase() in setOf("pdf", "docx", "jpg", "jpeg", "png", "webp", "zip")

private fun attachmentSizeLabel(bytes: Long): String = when {
    bytes < 1024L -> "$bytes o"
    bytes < 1024L * 1024L -> String.format(Locale.FRANCE, "%.1f Ko", bytes / 1024.0)
    else -> String.format(Locale.FRANCE, "%.1f Mo", bytes / (1024.0 * 1024.0))
}

private fun attachmentTypeLabel(name: String): String = when (name.substringAfterLast('.', "").lowercase(Locale.ROOT)) {
    "pdf" -> "PDF"
    "docx" -> "Word"
    "jpg", "jpeg", "png", "webp" -> "Image"
    "zip" -> "ZIP"
    else -> "Fichier"
}

/**
 * Transfers the structured instance preparation into the existing JURIS chat.
 * This is a prompt hand-off, not a second assistant or a separate chat endpoint.
 */
private fun preparationMatchesInstance(rawPreparation: String, selectedInstance: String?): Boolean {
    if (selectedInstance.isNullOrBlank()) return false
    val prepared = runCatching { JSONObject(rawPreparation).optString("instance") }.getOrNull()
    val expected = if (selectedInstance.equals("F3SCT", ignoreCase = true)) "FS" else selectedInstance
    return prepared.equals(expected, ignoreCase = true)
}

private fun instancePreparationInput(objet: String, agenda: String): String = buildString {
    if (objet.isNotBlank()) append("OBJET ET CONTEXTE :\n").append(objet.trim())
    if (agenda.isNotBlank()) {
        if (isNotEmpty()) append("\n\n")
        append("ORDRE DU JOUR :\n").append(agenda.trim())
    }
}

private fun preparationMatchesObject(rawPreparation: String, input: String): Boolean =
    runCatching { JSONObject(rawPreparation).optString("objet") == input.trim() }.getOrDefault(false)

private fun preparationLabel(key: String): String = when (key) {
    "instance" -> "Instance"
    "objet" -> "Objet examiné"
    "points" -> "Points de préparation"
    "code" -> "Thème"
    "libelle" -> "Sujet"
    "questions" -> "Questions à poser"
    "documents" -> "Documents à demander"
    "documents_a_demander" -> "Documents à réunir"
    "qualification" -> "Niveau de qualification"
    "qualification_a_completer" -> "Qualification à compléter"
    "notice" -> "Précautions"
    "legal_research" -> "Recherche juridique"
    "provider" -> "Source de recherche"
    "status" -> "État de la recherche"
    "requested_date" -> "Date de référence"
    "sources" -> "Sources identifiées"
    "searches" -> "Recherches effectuées"
    "family" -> "Famille juridique"
    "title" -> "Intitulé"
    "article" -> "Article"
    "official_number" -> "Référence officielle"
    "decision_date" -> "Date de décision"
    "case_number" -> "Numéro de décision"
    "excerpt" -> "Extrait"
    "official_url" -> "Lien officiel"
    "full_text_retrieved" -> "Texte intégral récupéré"
    "verification_note" -> "Note de vérification"
    "version_status" -> "État de la version"
    "valid_from" -> "En vigueur depuis"
    "valid_to" -> "En vigueur jusqu'au"
    "legal_conclusion" -> "Conclusion juridique établie"
    "result_count" -> "Nombre de résultats"
    "cst_qualification" -> "Compétence du CST"
    "fs_qualification" -> "Compétence de la formation spécialisée"
    "fs_operational_qualification" -> "Analyse opérationnelle de la formation spécialisée"
    "cst_fs_competence_routing" -> "Répartition des compétences CST / formation spécialisée"
    "cst_agenda_request" -> "Point inscrit à l'ordre du jour"
    "instance_meeting_deadlines" -> "Délais de réunion"
    "annual_meeting_frequency" -> "Fréquence annuelle"
    "fs_agenda_preparation" -> "Préparation de l'ordre du jour"
    "qualification" -> "Qualification"
    "status" -> "Statut"
    "notice" -> "Information"
    else -> key.replace('_', ' ').replaceFirstChar { it.uppercase() }
}

@Composable
private fun InstanceStep(number: String, title: String, description: String) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 4.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Surface(color = SteelBlue, shape = RoundedCornerShape(10.dp)) {
            Box(Modifier.size(32.dp), contentAlignment = Alignment.Center) {
                Text(number, color = Color.White, fontWeight = FontWeight.Bold)
            }
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(title, color = Navy, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            Text(description, color = Color(0xFF52677C), fontSize = 12.sp)
        }
    }
}

@Composable
private fun SessionItemsSection(title: String, items: List<String>) {
    if (items.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(title, color = SteelBlue, fontWeight = FontWeight.SemiBold)
        items.forEachIndexed { index, raw ->
            val display = remember(raw) {
                runCatching {
                    val item = JSONObject(raw)
                    listOf("title", "name", "description", "question", "document", "assignee", "due_date", "status")
                        .mapNotNull { key -> item.optString(key).takeIf { it.isNotBlank() && it != "null" } }
                        .distinct()
                        .joinToString(" — ")
                        .ifBlank { item.toString() }
                }.getOrElse { raw }
            }
            Text("• $display", color = Navy, style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun InstancePreparationContent(raw: String) {
    val data = remember(raw) { runCatching { JSONObject(raw) }.getOrNull() }
    if (data == null) {
        Text("Le résultat de préparation n'a pas pu être interprété. Relancez la préparation ou contactez le support.", color = Navy)
        return
    }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        val instance = data.optString("instance")
        val objectText = data.optString("objet")
        if (instance.isNotBlank()) Text(if (instance == "FS") "Formation spécialisée (F3SCT)" else instance, color = SteelBlue, fontWeight = FontWeight.Bold)
        if (objectText.isNotBlank()) Text(objectText, color = Navy, fontWeight = FontWeight.SemiBold)
        val points = data.optJSONArray("points")
        if (points != null) {
            for (i in 0 until points.length()) {
                val point = points.optJSONObject(i) ?: continue
                Card(colors = CardDefaults.cardColors(containerColor = Glacier), shape = RoundedCornerShape(12.dp)) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                        Text(point.optString("libelle", "Point à examiner"), color = Navy, fontWeight = FontWeight.SemiBold)
                        val questions = point.optJSONArray("questions")
                        if (questions != null && questions.length() > 0) {
                            Text("Questions à poser", color = SteelBlue, fontWeight = FontWeight.SemiBold)
                            for (j in 0 until questions.length()) {
                                Text("• " + questions.optString(j), color = Navy, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        val documents = point.optJSONArray("documents")
                        if (documents != null && documents.length() > 0) {
                            Text("Documents à demander", color = SteelBlue, fontWeight = FontWeight.SemiBold)
                            for (j in 0 until documents.length()) {
                                Text("• " + documents.optString(j), color = Navy, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        val qualification = point.optString("qualification")
                        if (qualification.isNotBlank()) Text("Statut : piste à confirmer", color = Color(0xFF8A5A16), style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
        val documents = data.optJSONArray("documents_a_demander")
        if (documents != null && documents.length() > 0) {
            Text("Liste récapitulative des documents", color = Navy, fontWeight = FontWeight.SemiBold)
            for (i in 0 until documents.length()) Text("• " + documents.optString(i), color = Navy, style = MaterialTheme.typography.bodySmall)
        }
        val meetingDeadlines = data.optJSONObject("instance_meeting_deadlines")
        if (meetingDeadlines != null) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color.White),
                border = androidx.compose.foundation.BorderStroke(1.dp, Border),
                shape = RoundedCornerShape(12.dp)
            ) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Délais de réunion", color = Navy, fontWeight = FontWeight.SemiBold)
                    Text("Date de séance : " + meetingDeadlines.optString("meeting_date"), color = Navy)
                    val convocationDays = meetingDeadlines.optInt("convocation_minimum_days_before", 15)
                    Text(
                        "Convocation au plus tard le " + meetingDeadlines.optString("convocation_target_date") +
                            " ($convocationDays jours avant)",
                        color = Navy,
                        style = MaterialTheme.typography.bodySmall
                    )
                    Text(
                        "Documents nécessaires au plus tard le " + meetingDeadlines.optString("documents_target_date") +
                            " (8 jours avant)",
                        color = Navy,
                        style = MaterialTheme.typography.bodySmall
                    )
                    Text(
                        "Références : " + meetingDeadlines.optJSONArray("references")?.let { refs ->
                            (0 until refs.length()).joinToString(", ") { refs.optString(it) }
                        }.orEmpty(),
                        color = SteelBlue,
                        style = MaterialTheme.typography.bodySmall
                    )
                    val deadlineNotice = meetingDeadlines.optString("notice")
                    if (deadlineNotice.isNotBlank()) Text(deadlineNotice, color = Color(0xFF62768A), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        val research = data.optJSONObject("legal_research")
        if (research != null) {
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), border = androidx.compose.foundation.BorderStroke(1.dp, Border), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Recherche juridique", color = Navy, fontWeight = FontWeight.SemiBold)
                    val status = research.optString("status", "NON PRÉCISÉ")
                    Text("État : " + when (status) {
                        "NOT_CONFIGURED" -> "Recherche en direct non configurée"
                        "SEARCHED" -> "Recherche effectuée"
                        "PARTIAL" -> "Recherche partielle"
                        "NO_RESULT" -> "Aucun résultat trouvé"
                        "UNAVAILABLE" -> "Service de recherche indisponible"
                        else -> status
                    }, color = if (status == "SEARCHED") SteelBlue else Color(0xFF8A5A16), style = MaterialTheme.typography.bodySmall)
                    val date = research.optString("requested_date")
                    if (date.isNotBlank()) Text("Date de référence : $date", color = Navy, style = MaterialTheme.typography.bodySmall)
                    val sources = research.optJSONArray("sources")
                    if (sources != null && sources.length() > 0) {
                        Text("Sources identifiées", color = SteelBlue, fontWeight = FontWeight.SemiBold)
                        for (i in 0 until sources.length()) {
                            val source = sources.optJSONObject(i) ?: continue
                            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                Text(source.optString("title", "Source sans titre"), color = Navy, fontWeight = FontWeight.Medium)
                                val article = source.optString("article")
                                if (article.isNotBlank()) Text(article, color = Navy, style = MaterialTheme.typography.bodySmall)
                                val note = source.optString("verification_note")
                                if (note.isNotBlank()) Text(note, color = Color(0xFF62768A), style = MaterialTheme.typography.bodySmall)
                                val excerpt = source.optString("excerpt")
                                if (excerpt.isNotBlank()) Text(excerpt.take(700), color = Navy, style = MaterialTheme.typography.bodySmall)
                                val url = source.optString("official_url")
                                if (url.isNotBlank()) Text(url, color = SteelBlue, style = MaterialTheme.typography.bodySmall)
                            }
                            if (i < sources.length() - 1) Spacer(Modifier.height(6.dp))
                        }
                    } else {
                        Text("Aucune source juridique n'a été retournée. La fiche de préparation ne constitue pas une recherche juridique.", color = Color(0xFF8A5A16), style = MaterialTheme.typography.bodySmall)
                    }
                    val notice = research.optString("notice")
                    if (notice.isNotBlank()) Text(notice, color = Color(0xFF62768A), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        val notice = data.optString("notice")
        if (notice.isNotBlank()) Text(notice, color = Color(0xFF62768A), style = MaterialTheme.typography.bodySmall)
        listOf("cst_qualification", "fs_qualification", "fs_operational_qualification").forEach { key ->
            val qualification = data.optJSONObject(key) ?: return@forEach
            Card(colors = CardDefaults.cardColors(containerColor = Color.White), border = androidx.compose.foundation.BorderStroke(1.dp, Border), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(preparationLabel(key), color = Navy, fontWeight = FontWeight.SemiBold)
                    val status = qualification.optString("status")
                    if (status.isNotBlank()) Text("État : $status", color = SteelBlue, style = MaterialTheme.typography.bodySmall)
                    val conclusion = qualification.optString("conclusion")
                    if (conclusion.isNotBlank()) Text(conclusion, color = Navy, style = MaterialTheme.typography.bodySmall)
                    val reasons = qualification.optJSONArray("reasons") ?: qualification.optJSONArray("questions")
                    if (reasons != null) for (i in 0 until reasons.length()) Text("• " + reasons.optString(i), color = Navy, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

private fun boundedPreparationSection(value: String, limit: Int): String {
    val clean = value.trim()
    val notice = "\n[Section abrégée : vérifier les éléments non repris dans le dossier complet.]"
    return if (clean.length <= limit) clean else clean.take(limit - notice.length) + notice
}

private fun buildJurisInstancePrompt(rawPreparation: String): String {
    val data = runCatching { JSONObject(rawPreparation) }.getOrNull()
        ?: return "Préparation non structurée : vérifier le contexte avant toute conclusion.\n" +
            boundedPreparationSection(rawPreparation, 3000)
    val instance = data.optString("instance")
    val mission = when (instance) {
        "CST" -> "Analyse le projet soumis au CST : impacts sur les agents et services, justifications de l'administration, alternatives et propositions d'amendements ou de garanties à discuter."
        "CAP" -> "Prépare la défense du fonctionnaire : statut, décision, matérialité des faits, qualification juridique, procédure, proportionnalité si pertinente et voies de contestation à vérifier."
        "CCP" -> "Prépare la défense du contractuel : nature et fondement du contrat, motifs, renouvellement ou rupture, garanties de procédure et voies de contestation à vérifier."
        "FS", "F3SCT" -> "Prépare le travail de la formation spécialisée : exposition, faits et risques constatés, mesures immédiates ou de prévention à examiner, propositions, responsables et suivi."
        else -> "Identifie d'abord l'instance compétente et son rôle dans la situation décrite."
    }
    val points = data.optJSONArray("points")
    val pointText = buildString {
        if (points != null) {
            for (index in 0 until minOf(points.length(), 8)) {
                val point = points.optJSONObject(index) ?: continue
                append("- ").append(point.optString("libelle").take(100))
                val questions = point.optJSONArray("questions")
                if (questions != null && questions.length() > 0) {
                    append(" : ").append(questions.optString(0).take(130))
                }
                append("\n")
            }
            if (points.length() > 8) append("Autres pistes : consulter le dossier complet.\n")
        }
    }

    val research = data.optJSONObject("legal_research")
    val sources = research?.optJSONArray("sources")
    val sourceText = buildString {
        if (sources != null) {
            for (index in 0 until minOf(sources.length(), 8)) {
                val source = sources.optJSONObject(index) ?: continue
                // Keep one bounded reference per selected source. The chat
                // must retrieve its own evidence, not rely on copied excerpts.
                val reference = listOf("article", "official_number", "case_number", "source_id")
                    .map { source.optString(it).take(55) }
                    .firstOrNull { it.isNotBlank() && it != "null" }.orEmpty()
                val status = if (source.optBoolean("full_text_retrieved")) "texte récupéré" else "extrait/métadonnées"
                append("- ").append(reference).append(" ")
                    .append(source.optString("title", "Source sans titre").take(72))
                    .append(" [").append(status).append("]\n")
            }
        }
    }
    val documents = data.optJSONArray("documents_a_demander")
    val documentText = if (documents == null) "" else
        (0 until minOf(documents.length(), 8)).joinToString(" ; ") { documents.optString(it).take(100) }
    val qualificationText = listOf(
        "cst_qualification", "fs_qualification", "fs_operational_qualification",
        "cst_fs_competence_routing", "cst_agenda_request", "instance_meeting_deadlines",
        "annual_meeting_frequency", "fs_agenda_preparation"
    ).mapNotNull { key ->
        data.optJSONObject(key)?.let { "$key : ${it.optString("status", "à vérifier").take(70)}" }
    }.joinToString("\n")

    // Keep independently bounded sections instead of silently cutting the
    // concatenated context before the references or the mission.
    return buildString {
        append("Préparer un argumentaire syndical contradictoire avec JURIS.\n")
        append("INSTANCE : ").append(if (instance == "FS") "F3SCT (FS)" else instance.take(20)).append("\n")
        append("OBJET DÉCLARÉ : ").append(boundedPreparationSection(data.optString("objet"), 1150)).append("\n")
        append("\nPISTES DE PRÉPARATION :\n").append(boundedPreparationSection(pointText, 550))
        append("\nPIÈCES À RÉUNIR :\n").append(boundedPreparationSection(documentText, 280))
        append("\nCONTRÔLES INDICATIFS :\n").append(boundedPreparationSection(qualificationText, 280))
        if (research != null) {
            append("\nRECHERCHE : ").append(research.optString("status").take(40))
                .append(" ; date de recherche : ").append(research.optString("requested_date").take(20))
        }
        append("\nRÉFÉRENCES À REVÉRIFIER (pas des preuves acquises) :\n")
            .append(sourceText)
        append("\nMISSION JURIS : ").append(mission)
        append("\nVérifie la compétence, le statut, les dates des faits et les sources officielles applicables. ")
        append("Distingue les faits déclarés, les faits documentés, les hypothèses et les conclusions. ")
        append("Présente les arguments syndicaux étayés, les objections plausibles de l'administration ")
        append("(ne les présente pas comme réellement formulées), les contre-arguments et les limites. ")
        append("Distingue les irrégularités démontrées des pistes à vérifier. ")
        append("Prépare les questions à poser, les pièces manquantes et les actions prioritaires. ")
        append("Les dates et références ci-dessus sont des pistes à contrôler à nouveau dans le corpus et PISTE. ")
        append("N'invente aucun fait, délai, avis, source ou droit ; ne garantis pas l'issue d'un recours.")
    }.take(5000)
}


private val instances = listOf(
    InstanceCard("CST", "Comité social territorial", "Organisation et conditions de travail"),
    InstanceCard("CAP", "Commission administrative paritaire", "Carrière et situations individuelles"),
    InstanceCard("CCP", "Commission consultative paritaire", "Agents contractuels"),
    InstanceCard("F3SCT", "Formation spécialisée", "Santé, sécurité et conditions de travail")
)

/**
 * Native standard/admin home. Authentication and API actions are injected by the
 * application host; this view never fabricates a login or a legal answer.
 */
@Composable
fun NativeHomeScreen(
    administrationEdition: Boolean,
    authenticated: Boolean,
    onSignIn: () -> Unit,
    onSignOut: () -> Unit,
    organizations: List<DikeviaOrganization>,
    selectedOrganizationId: String?,
    publicService: String,
    onPublicServiceChange: (String) -> Unit,
    employer: String,
    onEmployerChange: (String) -> Unit,
    employerDetails: String,
    onEmployerDetailsChange: (String) -> Unit,
    confirmLocalDocumentAiTransfer: Boolean,
    onConfirmLocalDocumentAiTransferChange: (Boolean) -> Unit,
    onSelectOrganization: (String) -> Unit,
    chatTranscript: List<JurisChatMessage>,
    chatStatus: String,
    sending: Boolean,
    instancePreparation: String,
    preparingInstance: Boolean,
    savedSessions: List<DikeviaInstanceSession>,
    chatHistory: List<DikeviaConversation>,
    loadingChatHistory: Boolean,
    onRefreshChatHistory: () -> Unit,
    onOpenChatHistory: (DikeviaConversation) -> Unit,
    onRestoreDossierChat: (DikeviaConversation, () -> Unit) -> Unit,
    onLoadDossier: suspend (String, Boolean) -> DikeviaLegalDossier?,
    onDownloadDossierPdf: suspend (String) -> ByteArray,
    onSaveDossier: suspend (DikeviaLegalDossier, Map<String, String>) -> DikeviaLegalDossier,
    onSearchLibrary: suspend (String, String?, Boolean) -> JSONObject,
    onDeleteChatHistory: (DikeviaConversation) -> Unit,
    onNewChat: () -> Unit,
    savingSession: Boolean,
    onSaveSession: (String, String, String, String, String) -> Unit,
    onRefreshSessions: () -> Unit,
    onPrepareInstance: (String, String, String?) -> Unit,
    onSendQuestion: (String, List<JurisChatAttachment>) -> Unit,
    onReadAloud: (String) -> Unit,
    onStopReading: () -> Unit,
    isSpeaking: Boolean,
    onExportPdf: (String) -> Unit,
    onCreateZip: (List<JurisChatAttachment>) -> Unit,
    benchmarkProgress: FptBenchmarkProgress,
    benchmarkDataset: FptBenchmarkDataset,
    onBenchmarkDatasetChange: (FptBenchmarkDataset) -> Unit,
    onStartBenchmark: () -> Unit,
    onStartSolonBenchmark: (FptBenchmarkMode) -> Unit,
    onResumeBenchmark: (String) -> Unit,
    onStopBenchmark: () -> Unit,
    onExportBenchmark: (String) -> Unit,
    onImportBenchmark: () -> Unit,
    onCompareBenchmarks: (String, String) -> Unit,
    modifier: Modifier = Modifier,
    onRetryOrganizations: () -> Unit = {},
    restoringSession: Boolean = false,
    loginInProgress: Boolean = false,
    sessionRestoreFailed: Boolean = false,
    onRetrySession: () -> Unit = {}
) {
    var question by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    var attachments by remember(authenticated, selectedOrganizationId) { mutableStateOf<List<JurisChatAttachment>>(emptyList()) }
    var attachmentError by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    var voiceMode by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    val context = LocalContext.current
    val activeTerritoryScope = INSTALLATION_TERRITORY_SCOPE.takeUnless { administrationEdition }
    var territoryChoice by remember(activeTerritoryScope) {
        mutableStateOf(activeTerritoryScope?.let { readTerritory(context, it) })
    }
    var welcomeOpen by remember { mutableStateOf(!administrationEdition && !welcomeSeen(context)) }
    val needsTerritory = activeTerritoryScope != null && (territoryChoice == null || territoryChoice?.employerName.isNullOrBlank())
    var territorySetupOpen by remember(activeTerritoryScope) {
        mutableStateOf(needsTerritory)
    }
    var tutorialOpen by remember(activeTerritoryScope) {
        mutableStateOf(activeTerritoryScope != null && !tutorialSeen(context, activeTerritoryScope))
    }
    val clipboard = LocalClipboardManager.current
    var selectedInstance by remember(authenticated, selectedOrganizationId) { mutableStateOf<String?>(null) }
    var instanceObjet by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    var instanceAgenda by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    var sessionTitle by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    var sessionDate by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    val sessionDateValid = sessionDate.isBlank() || runCatching {
        val raw = sessionDate.trim()
        raw.matches(Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")) && LocalDate.parse(raw).year in 1..9999
    }.getOrDefault(false)
    var sessionMinutes by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    var requestedPreparation by remember(authenticated, selectedOrganizationId) {
        mutableStateOf<Triple<String, String, String>?>(null)
    }
    val currentPreparationInput = instancePreparationInput(instanceObjet, instanceAgenda)
    val currentPreparationMatches = !preparingInstance && instancePreparation.isNotBlank() &&
        preparationMatchesInstance(instancePreparation, selectedInstance) &&
        preparationMatchesObject(instancePreparation, currentPreparationInput) &&
        requestedPreparation == selectedInstance?.let {
            Triple(it, currentPreparationInput, sessionDate.trim())
        }
    val visibleSessions = savedSessions.filter { saved ->
        val selected = selectedInstance
        selected == null || saved.instanceCode.equals(selected, ignoreCase = true) ||
            (selected == "F3SCT" && saved.instanceCode.equals("FS", ignoreCase = true))
    }
    var openedSession by remember(authenticated, selectedOrganizationId) { mutableStateOf<DikeviaInstanceSession?>(null) }
    var instancePanelOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var workspaceMenuOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var dossierWorkspaceOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var draftingWorkspaceOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var libraryWorkspaceOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var workspaceInstancePickerOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var contextPanelOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var benchmarkPanelOpen by remember(authenticated, selectedOrganizationId) { mutableStateOf(false) }
    var conversationToDelete by remember(authenticated, selectedOrganizationId) { mutableStateOf<DikeviaConversation?>(null) }
    val drawerState = rememberDrawerState(initialValue = DrawerValue.Closed)
    val drawerScope = rememberCoroutineScope()
    val chatScrollState = rememberScrollState()
    val attachmentScope = rememberCoroutineScope()
    val filePicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        val organizationAtSelection = selectedOrganizationId
        if (authenticated && organizationAtSelection != null && uris.isNotEmpty()) attachmentScope.launch {
            val (loaded, problems) = withContext(Dispatchers.IO) {
                val results = uris.map { uri ->
                    runCatching {
                        val name = context.contentResolver.query(
                            uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null
                        )?.use { cursor ->
                            if (cursor.moveToFirst()) cursor.getString(0) else null
                        } ?: "piece_jointe"
                        require(isSupportedChatAttachment(name)) {
                            "Format non pris en charge : " + name
                        }
                        val maxBytes = if (name.endsWith(".zip", ignoreCase = true)) {
                            60 * 1024 * 1024
                        } else {
                            20 * 1024 * 1024
                        }
                        val bytes = context.contentResolver.openInputStream(uri)?.use { input ->
                            val output = java.io.ByteArrayOutputStream()
                            val buffer = ByteArray(16 * 1024)
                            var total = 0
                            while (true) {
                                val count = input.read(buffer)
                                if (count < 0) break
                                total += count
                                require(total <= maxBytes) { "Fichier trop volumineux : " + name }
                                output.write(buffer, 0, count)
                            }
                            output.toByteArray()
                        } ?: error("Impossible de lire " + name)
                        require(bytes.isNotEmpty()) { "Fichier vide : " + name }
                        JurisChatAttachment(
                            name,
                            context.contentResolver.getType(uri) ?: "application/octet-stream",
                            bytes
                        )
                    }
                }
                results.mapNotNull { it.getOrNull() } to
                    results.mapNotNull { it.exceptionOrNull()?.message }
            }
            // A picker can return after sign-out or an organization switch.
            if (!authenticated || selectedOrganizationId != organizationAtSelection) return@launch
            val combined = attachments.toMutableList()
            var skipped = 0
            loaded.forEach { item ->
                if (combined.size < 8 &&
                    combined.sumOf { it.bytes.size } + item.bytes.size <= 60 * 1024 * 1024
                ) {
                    combined.add(item)
                } else {
                    skipped++
                }
            }
            attachments = combined
            attachmentError = (
                problems + if (skipped > 0) listOf(
                    "Limite de 8 pièces ou 60 Mo au total atteinte : " + skipped + " pièce(s) ignorée(s)."
                ) else emptyList()
            ).distinct().take(2).joinToString(" · ")
        }
    }
    var pendingPhotoUri by remember(authenticated, selectedOrganizationId) { mutableStateOf<Uri?>(null) }
    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { success ->
        val uri = pendingPhotoUri
        pendingPhotoUri = null
        val organizationAtCapture = selectedOrganizationId
        if (authenticated && organizationAtCapture != null && success && uri != null) attachmentScope.launch {
            val photoResult = withContext(Dispatchers.IO) {
                runCatching {
                    context.contentResolver.openInputStream(uri)?.use { input ->
                        val output = java.io.ByteArrayOutputStream()
                        val buffer = ByteArray(16 * 1024)
                        var total = 0
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            total += count
                            require(total <= 20 * 1024 * 1024) {
                                "Photo trop volumineuse (20 Mo maximum)."
                            }
                            output.write(buffer, 0, count)
                        }
                        output.toByteArray()
                    } ?: error("Impossible de lire la photo.")
                }
            }
            if (!authenticated || selectedOrganizationId != organizationAtCapture) return@launch
            val photo = photoResult.getOrNull()
            if (photo != null && photo.isNotEmpty() &&
                attachments.size < 8 &&
                attachments.sumOf { it.bytes.size } + photo.size <= 60 * 1024 * 1024
            ) {
                attachments = attachments + JurisChatAttachment(
                    "photo_" + System.currentTimeMillis() + ".jpg", "image/jpeg", photo
                )
                attachmentError = ""
            } else {
                attachmentError = photoResult.exceptionOrNull()?.message
                    ?: "Photo non ajoutée : limite de 8 pièces ou 60 Mo au total atteinte."
            }
        }
    }
    var voiceListening by remember { mutableStateOf(false) }
    var orbState by remember { mutableStateOf(JurisOrbState.READY) }
    val voiceInput = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        voiceListening = false
        val spoken = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
        if (!spoken.isNullOrBlank()) question = listOf(question.trim(), spoken.trim()).filter { it.isNotBlank() }.joinToString(" ")
    }

    // Operational states are driven by observable UI/backend signals only.
    LaunchedEffect(sending, chatStatus, preparingInstance, voiceListening) {
        when {
            voiceListening -> orbState = JurisOrbState.LISTENING
            preparingInstance -> orbState = JurisOrbState.SEARCHING
            sending && chatStatus.contains("Recherche juridique", ignoreCase = true) ->
                orbState = JurisOrbState.SEARCHING
            sending -> orbState = JurisOrbState.ANALYZING
            else -> if (orbState !in listOf(JurisOrbState.COMPLETED, JurisOrbState.ERROR)) {
                orbState = JurisOrbState.READY
            }
        }
    }

    // Terminal feedback has its own lifecycle, independent from status refreshes.
    val latestMessage = chatTranscript.lastOrNull()
    LaunchedEffect(latestMessage?.content, latestMessage?.role, chatStatus, sending) {
        if (!sending && latestMessage?.role == "assistant" &&
            chatStatus.startsWith("Statut de vérification")
        ) {
            orbState = JurisOrbState.COMPLETED
            delay(2200)
            if (!sending && chatTranscript.lastOrNull()?.content == latestMessage.content) {
                orbState = JurisOrbState.READY
            }
        } else if (!sending &&
            latestMessage?.content?.startsWith("La demande n'a pas pu être traitée") == true
        ) {
            orbState = JurisOrbState.ERROR
            delay(2600)
            if (!sending && chatTranscript.lastOrNull()?.content == latestMessage.content) {
                orbState = JurisOrbState.READY
            }
        }
    }

    LaunchedEffect(chatTranscript.size, sending) {
        chatScrollState.animateScrollTo(chatScrollState.maxValue)
    }
    var lastAutoSpoken by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }
    LaunchedEffect(chatTranscript.lastOrNull()?.content, voiceMode) {
        val latest = chatTranscript.lastOrNull()
        if (voiceMode && latest?.role == "assistant" && latest.content != lastAutoSpoken) {
            lastAutoSpoken = latest.content
            onReadAloud(latest.content)
        }
    }

    conversationToDelete?.let { target ->
        AlertDialog(
            onDismissRequest = { conversationToDelete = null },
            title = { Text("Supprimer cette discussion ?") },
            text = { Text("« ${target.title} » sera définitivement supprimée de votre historique.") },
            confirmButton = {
                TextButton(onClick = {
                    onDeleteChatHistory(target)
                    conversationToDelete = null
                }) { Text("Supprimer", color = SteelBlue) }
            },
            dismissButton = {
                TextButton(onClick = { conversationToDelete = null }) { Text("Annuler") }
            }
        )
    }

    MaterialTheme {
        ModalNavigationDrawer(
            drawerState = drawerState,
            gesturesEnabled = !administrationEdition,
            drawerContent = {
                if (!administrationEdition) {
                    PremiumJurisDrawer(
                        selectedInstance = selectedInstance,
                        history = chatHistory,
                        historyLoading = loadingChatHistory,
                        territoryLabel = territoryChoice?.let {
                            "Commune de travail : ${it.commune.name} (${it.department.code}) · ${it.employerName}"
                        } ?: if (activeTerritoryScope != null) "Commune de travail non renseignée" else null,
                        organizationLabel = if (authenticated) organizations.firstOrNull {
                            it.id == selectedOrganizationId
                        }?.displayName else null,
                        onClose = { drawerScope.launch { drawerState.close() } },
                        onNewChat = {
                            onNewChat()
                            selectedInstance = null
                            question = ""
                            attachments = emptyList()
                            attachmentError = ""
                            voiceMode = false
                            onConfirmLocalDocumentAiTransferChange(false)
                            drawerScope.launch { drawerState.close() }
                        },
                        onDefense = {
                            onNewChat()
                            selectedInstance = null
                            attachments = emptyList()
                            attachmentError = ""
                            voiceMode = false
                            onConfirmLocalDocumentAiTransferChange(false)
                            question = "Je souhaite préparer la défense d'un agent territorial. Voici les faits et les dates : "
                            drawerScope.launch { drawerState.close() }
                        },
                        onContext = {
                            contextPanelOpen = true
                            drawerScope.launch { drawerState.close() }
                        },
                        onTutorial = {
                            tutorialOpen = true
                            drawerScope.launch { drawerState.close() }
                        },
                        // Always show the entry for signed-in beta users; access is
                        // still checked by the authenticated server before running.
                        showBenchmark = authenticated,
                        onBenchmark = {
                            benchmarkPanelOpen = true
                            drawerScope.launch { drawerState.close() }
                        },
                        onInstance = { code ->
                            requestedPreparation = null
                            selectedInstance = code
                            instanceObjet = ""
                            instanceAgenda = ""
                            sessionTitle = ""
                            sessionDate = ""
                            sessionMinutes = ""
                            instancePanelOpen = true
                            drawerScope.launch { drawerState.close() }
                        },
                        onOpenConversation = { conversation ->
                            selectedInstance = null
                            question = ""
                            attachments = emptyList()
                            attachmentError = ""
                            voiceMode = false
                            onConfirmLocalDocumentAiTransferChange(false)
                            onOpenChatHistory(conversation)
                            drawerScope.launch { drawerState.close() }
                        },
                        onDeleteConversation = { conversationToDelete = it },
                        onRefreshHistory = onRefreshChatHistory
                    )
                }
            }
        ) {
            Surface(
                modifier = modifier
                    .fillMaxSize()
                    .background(if (administrationEdition) Glacier else JurisVisuals.Background)
                    // Respect Android status/navigation bars and display cutouts on every device.
                    .windowInsetsPadding(WindowInsets.safeDrawing)
                    // Keep the composer visible when the software keyboard is open.
                    .imePadding(),
                color = if (administrationEdition) Glacier else JurisVisuals.Background
            ) {
                if (administrationEdition) {
                    Column(
                        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 22.dp, vertical = 18.dp)
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                            Column(Modifier.weight(1f)) {
                                Text("DIKÉVIA", color = Navy, fontSize = 13.sp, fontWeight = FontWeight.Bold, letterSpacing = 2.sp)
                                Text("Administration", color = Navy, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                            }
                            TextButton(onClick = if (authenticated) onSignOut else onSignIn) {
                                Text(if (authenticated) "Se déconnecter" else "Se connecter", color = SteelBlue)
                            }
                        }
                        Spacer(Modifier.height(24.dp))
                        AdminLanding()
                    }
                } else {
                    Column(
                        modifier = Modifier.fillMaxSize()
                            .background(JurisVisuals.Background)
                            .padding(horizontal = 16.dp, vertical = 6.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth().height(52.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            IconButton(
                                onClick = { drawerScope.launch { drawerState.open() } },
                                modifier = Modifier.size(42.dp)
                                    .semantics { contentDescription = "Ouvrir la navigation Dikévia" }
                            ) { Text("☰", color = JurisVisuals.Accent, fontSize = 23.sp) }
                            Column(modifier = Modifier.weight(1f).padding(start = 4.dp)) {
                                Text("DIKÉVIA", color = JurisVisuals.Muted,
                                    fontSize = 10.sp, fontWeight = FontWeight.Bold,
                                    letterSpacing = 1.8.sp)
                                Text(
                                    if (selectedInstance == null) "JURIS" else "JURIS · " + selectedInstance,
                                    color = JurisVisuals.Text,
                                    fontSize = 20.sp,
                                    fontWeight = FontWeight.SemiBold
                                )
                            }
                            TextButton(onClick = { workspaceMenuOpen = true }) {
                                Text("Modules", color = JurisVisuals.Accent, fontSize = 12.sp)
                            }
                            if (authenticated) {
                                IconButton(onClick = onSignOut,
                                    modifier = Modifier.semantics {
                                        contentDescription = "Se déconnecter"
                                    }
                                ) { Text("⇥", color = JurisVisuals.Muted, fontSize = 24.sp) }
                            } else {
                                TextButton(onClick = onSignIn, enabled = !restoringSession && !loginInProgress) {
                                    Text(if (restoringSession) "Restauration…" else if (loginInProgress) "Connexion…" else "Connexion",
                                        color = if (restoringSession || loginInProgress) JurisVisuals.Muted else JurisVisuals.Accent, fontSize = 12.sp)
                                }
                            }
                        }

                        if (!authenticated && sessionRestoreFailed && !restoringSession) {
                            Surface(color = JurisVisuals.Panel, shape = RoundedCornerShape(14.dp)) {
                                Column(Modifier.fillMaxWidth().padding(10.dp)) {
                                    Text("La connexion enregistrée n’a pas pu être restaurée.", color = JurisVisuals.Text, fontSize = 13.sp)
                                    TextButton(onClick = onRetrySession, enabled = !loginInProgress) {
                                        Text("Réessayer la restauration", color = JurisVisuals.Accent)
                                    }
                                }
                            }
                        }
                        if (authenticated && selectedOrganizationId == null) {
                            Surface(color = JurisVisuals.Panel, shape = RoundedCornerShape(14.dp)) {
                                Column(Modifier.fillMaxWidth().padding(10.dp)) {
                                    Text(chatStatus.ifBlank { "Sélectionnez votre organisation syndicale." },
                                        color = JurisVisuals.Text, fontSize = 12.sp)
                                    if (organizations.isNotEmpty()) {
                                        organizations.forEach { organization ->
                                            TextButton(onClick = { onSelectOrganization(organization.id) }) {
                                                Text(organization.displayName, color = JurisVisuals.Accent)
                                            }
                                        }
                                    } else {
                                        TextButton(onClick = onRetryOrganizations) {
                                            Text("Recharger les organisations", color = JurisVisuals.Accent)
                                        }
                                    }
                                }
                            }
                        }
                        PremiumJurisConversation(
                            messages = chatTranscript,
                            state = orbState,
                            sending = sending,
                            status = chatStatus,
                            scrollState = chatScrollState,
                            speaking = isSpeaking,
                            onCopy = { clipboard.setText(AnnotatedString(it)) },
                            onRead = onReadAloud,
                            onExport = onExportPdf,
                            onStopReading = onStopReading,
                            onOpenModules = { workspaceMenuOpen = true },
                            modifier = Modifier.weight(1f).fillMaxWidth()
                        )

                        val composerShape = RoundedCornerShape(22.dp)
                        val canCompose = authenticated && selectedOrganizationId != null && !sending
                        Column(
                            modifier = Modifier.fillMaxWidth()
                                .background(JurisVisuals.Panel, composerShape)
                                .border(1.dp, JurisVisuals.Stroke, composerShape)
                                .padding(horizontal = 8.dp, vertical = 4.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            if (attachmentError.isNotBlank()) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(
                                        attachmentError,
                                        modifier = Modifier.weight(1f),
                                        color = Color(0xFFFFC5B1),
                                        fontSize = 12.sp,
                                        maxLines = 3
                                    )
                                    TextButton(onClick = { attachmentError = "" }) {
                                        Text("Fermer", color = JurisVisuals.Accent)
                                    }
                                }
                            }
                            if (attachments.isNotEmpty()) {
                                var filesExpanded by remember { mutableStateOf(false) }
                                val totalBytes = attachments.sumOf { it.bytes.size.toLong() }
                                Surface(
                                    modifier = Modifier.fillMaxWidth(),
                                    color = JurisVisuals.Background,
                                    shape = RoundedCornerShape(14.dp),
                                    border = androidx.compose.foundation.BorderStroke(1.dp, JurisVisuals.Stroke)
                                ) {
                                    Column(Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                        verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                            Column(Modifier.weight(1f)) {
                                                Text("Pièces en préparation · ${attachments.size}/8",
                                                    color = JurisVisuals.Accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                                                Text("${attachmentSizeLabel(totalBytes)} / 60 Mo",
                                                    color = JurisVisuals.Muted, fontSize = 11.sp)
                                            }
                                            TextButton(onClick = { filesExpanded = !filesExpanded }) {
                                                Text(if (filesExpanded) "Masquer" else "Voir les pièces",
                                                    color = JurisVisuals.Accent, fontSize = 12.sp)
                                            }
                                        }
                                        if (!filesExpanded) {
                                            Text(
                                                attachments.joinToString(" · ") { it.fileName },
                                                modifier = Modifier.fillMaxWidth(),
                                                color = JurisVisuals.Text, fontSize = 12.sp, maxLines = 2,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                        }
                                        if (filesExpanded) {
                                            Column(
                                                Modifier.fillMaxWidth().heightIn(max = 132.dp).verticalScroll(rememberScrollState()),
                                                verticalArrangement = Arrangement.spacedBy(3.dp)
                                            ) {
                                                attachments.forEachIndexed { index, attachment ->
                                                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                                            Text(attachment.fileName, color = JurisVisuals.Text,
                                                                fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                                            Text(attachmentTypeLabel(attachment.fileName) + " · " +
                                                                attachmentSizeLabel(attachment.bytes.size.toLong()),
                                                                color = JurisVisuals.Muted, fontSize = 11.sp)
                                                        }
                                                        TextButton(onClick = {
                                                            attachments = attachments.filterIndexed { idx, _ -> idx != index }
                                                        }, modifier = Modifier.semantics {
                                                            contentDescription = "Retirer ${attachment.fileName}"
                                                        }) { Text("Retirer", color = JurisVisuals.Muted, fontSize = 12.sp) }
                                                    }
                                                }
                                            }
                                            TextButton(onClick = { onCreateZip(attachments.toList()) }) {
                                                Text("Exporter les pièces en ZIP", color = JurisVisuals.Accent, fontSize = 12.sp)
                                            }
                                        }
                                    }
                                }
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Checkbox(
                                        checked = confirmLocalDocumentAiTransfer,
                                        onCheckedChange = onConfirmLocalDocumentAiTransferChange
                                    )
                                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                        Text(
                                            "J'autorise l'analyse de ces pièces par le service IA.",
                                            color = JurisVisuals.Text,
                                            fontSize = 12.sp
                                        )
                                        Text(
                                            if (confirmLocalDocumentAiTransfer) "Autorisation accordée pour cette demande."
                                            else "Envoi désactivé tant que cette autorisation n'est pas accordée.",
                                            color = JurisVisuals.Muted,
                                            fontSize = 11.sp
                                        )
                                    }
                                }
                            }
                            var composerToolsOpen by remember { mutableStateOf(false) }
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                Box {
                                    TextButton(
                                        onClick = { composerToolsOpen = true },
                                        enabled = canCompose,
                                        modifier = Modifier.semantics { contentDescription = "Ajouter des pièces ou ouvrir les outils de saisie" },
                                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 8.dp)
                                    ) {
                                        Text("+", fontSize = 24.sp, color = if (canCompose) JurisVisuals.Accent else JurisVisuals.Muted)
                                    }
                                    DropdownMenu(expanded = composerToolsOpen, onDismissRequest = { composerToolsOpen = false }) {
                                        DropdownMenuItem(
                                            text = { Text("Joindre un fichier") },
                                            enabled = canCompose && attachments.size < 8,
                                            onClick = { composerToolsOpen = false; filePicker.launch(arrayOf("*/*")) }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("Photographier un document") },
                                            enabled = canCompose && attachments.size < 8,
                                            onClick = {
                                                composerToolsOpen = false
                                        runCatching {
                                            val directory = File(context.cacheDir, "camera").apply { mkdirs() }
                                            val file = File(directory, "juris_" + System.currentTimeMillis() + ".jpg")
                                            pendingPhotoUri = FileProvider.getUriForFile(
                                                context, context.packageName + ".fileprovider", file
                                            )
                                            pendingPhotoUri?.let { camera.launch(it) }
                                        }
                                            }
                                        )
                                        DropdownMenuItem(
                                            text = { Text(if (voiceMode) "Désactiver la lecture vocale" else "Activer la lecture vocale") },
                                            enabled = canCompose,
                                            onClick = {
                                                composerToolsOpen = false
                                                voiceMode = !voiceMode
                                                if (voiceMode) lastAutoSpoken = chatTranscript.lastOrNull()?.content.orEmpty()
                                                else onStopReading()
                                            }
                                        )
                                    }
                                }
                                BasicTextField(
                                    value = question,
                                    onValueChange = { question = it },
                                    modifier = Modifier.weight(1f).padding(vertical = 8.dp)
                                        .semantics { contentDescription = "Question juridique" },
                                    enabled = canCompose,
                                    textStyle = TextStyle(color = JurisVisuals.Text, fontSize = 15.sp, lineHeight = 21.sp),
                                    cursorBrush = SolidColor(JurisVisuals.Accent),
                                    minLines = 1,
                                    maxLines = 4,
                                    decorationBox = { inner ->
                                        Box(Modifier.fillMaxWidth()) {
                                            if (question.isEmpty()) {
                                                Text(if (sending) "Analyse en cours…" else if (authenticated) "Poser une question…" else "Connectez-vous",
                                                    color = JurisVisuals.Muted, fontSize = 15.sp)
                                            }
                                            inner()
                                        }
                                    }
                                )
                                if (question.isBlank() && attachments.isEmpty()) {
                                    TextButton(
                                        onClick = {
                                        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                                            putExtra(
                                                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                                                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
                                            )
                                            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "fr-FR")
                                            putExtra(RecognizerIntent.EXTRA_PROMPT, "Parlez à JURIS")
                                        }
                                        voiceListening = true
                                        runCatching { voiceInput.launch(intent) }
                                            .onFailure { voiceListening = false }
                                        },
                                        enabled = canCompose,
                                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 6.dp),
                                        modifier = Modifier.semantics { contentDescription = "Dicter une question à JURIS" }
                                    ) { Text("Dicter", color = if (canCompose) JurisVisuals.Accent else JurisVisuals.Muted, fontSize = 12.sp) }
                                } else {
                                    Button(
                                        onClick = {
                                            val value = question.trim()
                                            if (value.isNotEmpty() || attachments.isNotEmpty()) {
                                                onSendQuestion(
                                                    if (value.isBlank()) {
                                                        "JURIS, analyse les pièces jointes transmises et explique ce qu'elles établissent."
                                                    } else value,
                                                    attachments.toList()
                                                )
                                                question = ""
                                                attachments = emptyList()
                                            }
                                        },
                                        enabled = authenticated && selectedOrganizationId != null &&
                                            (question.isNotBlank() || attachments.isNotEmpty()) &&
                                            (attachments.isEmpty() || confirmLocalDocumentAiTransfer) &&
                                            !sending,
                                        shape = RoundedCornerShape(18.dp),
                                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                                        colors = ButtonDefaults.buttonColors(
                                            containerColor = JurisVisuals.Accent,
                                            contentColor = JurisVisuals.Background,
                                            disabledContainerColor = JurisVisuals.Raised,
                                            disabledContentColor = JurisVisuals.Muted
                                        ),
                                        modifier = Modifier.semantics { contentDescription = "Envoyer la question" }
                                    ) { Text("↑", fontSize = 20.sp, fontWeight = FontWeight.SemiBold) }
                                }
                            }
                        }
                        if (!sending && chatStatus.isNotBlank()) {
                            Text(
                                chatStatus.replace("PARTIELLEMENT_VERIFIE", "Partiellement vérifié")
                                    .replace("NON_VERIFIE", "Non vérifié"),
                                color = JurisVisuals.Muted, fontSize = 10.sp, maxLines = 2,
                                modifier = Modifier.padding(horizontal = 4.dp)
                            )
                        }
                        if (!authenticated) {
                            Text(
                                "Connexion sécurisée requise pour accéder à votre espace.",
                                color = JurisVisuals.Muted,
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                    }
                }
            }
        }
    }

    if (workspaceMenuOpen && !administrationEdition) {
        JurisWorkspaceMenu(
            state = orbState,
            canWork = authenticated && selectedOrganizationId != null && !sending,
            canAttach = attachments.size < 8,
            unavailableReason = when {
                !authenticated -> "Connectez-vous pour utiliser les outils syndicaux."
                selectedOrganizationId == null -> chatStatus.ifBlank { "Sélectionnez une organisation syndicale." }
                sending -> "Juris traite une demande. Les outils seront accessibles après ce traitement."
                else -> ""
            },
            unavailableActionLabel = when {
                !authenticated -> "Se connecter"
                selectedOrganizationId == null -> if (organizations.isEmpty()) "Recharger les organisations" else "Choisir mon organisation"
                else -> ""
            },
            unavailableAction = if (!authenticated || selectedOrganizationId == null) {
                {
                    workspaceMenuOpen = false
                    if (!authenticated) onSignIn()
                    else if (organizations.isEmpty()) onRetryOrganizations()
                    else contextPanelOpen = true
                }
            } else null,
            onDismiss = { workspaceMenuOpen = false },
            onSelectInstance = { code ->
                if (authenticated && selectedOrganizationId != null && !sending &&
                    instances.any { it.acronym == code }) {
                    if (selectedInstance != code) {
                        requestedPreparation = null
                        selectedInstance = code
                        instanceObjet = ""
                        instanceAgenda = ""
                        sessionTitle = ""
                        sessionDate = ""
                        sessionMinutes = ""
                    }
                    workspaceMenuOpen = false
                    instancePanelOpen = true
                }
            },
            onSelect = { action ->
                workspaceMenuOpen = false
                // Recheck the live access state; selecting a shortcut must
                // never submit a question, erase a draft or transfer a document.
                if (authenticated && selectedOrganizationId != null && !sending) {
                    when (action) {
                        WorkspaceAction.DOSSIERS -> dossierWorkspaceOpen = true
                        WorkspaceAction.INSTANCES -> workspaceInstancePickerOpen = true
                        WorkspaceAction.DOCUMENTS -> if (attachments.size < 8) filePicker.launch(arrayOf("*/*"))
                        WorkspaceAction.DRAFTING -> draftingWorkspaceOpen = true
                        WorkspaceAction.SOURCES -> libraryWorkspaceOpen = true
                    }
                }
            }
        )
    }

    if (dossierWorkspaceOpen && !administrationEdition && authenticated && selectedOrganizationId != null) {
        androidx.compose.runtime.key(selectedOrganizationId) {
            DossierWorkspace(
                conversations = chatHistory,
                loadingHistory = loadingChatHistory,
                onRefreshHistory = onRefreshChatHistory,
                onLoadDossier = onLoadDossier,
                onDownloadDossierPdf = onDownloadDossierPdf,
                onSaveDossier = onSaveDossier,
                canResume = !sending && question.isBlank() && attachments.isEmpty() && !voiceMode && !confirmLocalDocumentAiTransfer,
                onResume = { conversation, request ->
                    if (!sending && question.isBlank() && attachments.isEmpty() && !voiceMode && !confirmLocalDocumentAiTransfer) {
                        dossierWorkspaceOpen = false
                        onRestoreDossierChat(conversation) {
                            if (question.isBlank() && attachments.isEmpty()) {
                                selectedInstance = null
                                question = request
                            }
                        }
                    }
                },
                onDismiss = { dossierWorkspaceOpen = false }
            )
        }
    }

    if (libraryWorkspaceOpen && !administrationEdition && authenticated && selectedOrganizationId != null) {
        androidx.compose.runtime.key(selectedOrganizationId) {
            LegalLibraryWorkspace(
                canInsert = question.isBlank() && !sending,
                onSearch = onSearchLibrary,
                onInsert = { request ->
                    if (authenticated && selectedOrganizationId != null && !sending && question.isBlank()) {
                        question = request
                        libraryWorkspaceOpen = false
                    }
                },
                onDismiss = { libraryWorkspaceOpen = false }
            )
        }
    }

    if (draftingWorkspaceOpen && !administrationEdition && authenticated && selectedOrganizationId != null) {
        androidx.compose.runtime.key(selectedOrganizationId) {
            DraftingWorkspace(
                canInsert = question.isBlank() && !sending,
                onInsert = { request ->
                    if (authenticated && selectedOrganizationId != null && !sending && question.isBlank()) {
                        question = request
                        draftingWorkspaceOpen = false
                    }
                },
                onDismiss = { draftingWorkspaceOpen = false }
            )
        }
    }

    if (workspaceInstancePickerOpen && !administrationEdition) {
        AlertDialog(
            onDismissRequest = { workspaceInstancePickerOpen = false },
            title = { Text("Choisir une instance") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    instances.forEach { instance ->
                        TextButton(onClick = {
                            if (selectedInstance != instance.acronym) {
                                requestedPreparation = null
                                selectedInstance = instance.acronym
                                instanceObjet = ""
                                instanceAgenda = ""
                                sessionTitle = ""
                                sessionDate = ""
                                sessionMinutes = ""
                            }
                            workspaceInstancePickerOpen = false
                            instancePanelOpen = true
                        }) { Text(instance.acronym + " — " + instance.title) }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { workspaceInstancePickerOpen = false }) { Text("Fermer") } }
        )
    }

    if (instancePanelOpen && !administrationEdition) {
        AlertDialog(
            onDismissRequest = { instancePanelOpen = false },
            title = {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(selectedInstance?.let { "Espace $it" } ?: "Instances", color = Navy)
                    instances.firstOrNull { it.acronym == selectedInstance }?.let {
                        Text(it.title, color = SteelBlue, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                        Text(it.description, color = Color(0xFF52677C), fontSize = 12.sp)
                    }
                }
            },
            text = {
                Column(
                    modifier = Modifier.fillMaxWidth().heightIn(max = 560.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                                        if (selectedInstance != null) {
                                            Spacer(Modifier.height(12.dp))
                                            if (!authenticated || selectedOrganizationId == null) {
                                                Text(
                                                    if (!authenticated) {
                                                        "Connectez-vous pour préparer cette instance avec JURIS."
                                                    } else {
                                                        "Aucune organisation active n'est sélectionnée pour ce compte."
                                                    },
                                                    modifier = Modifier.fillMaxWidth(),
                                                    color = Color(0xFF8A5A16),
                                                    style = MaterialTheme.typography.bodySmall
                                                )
                                            }
                                            InstanceStep("1", "Préparer la séance", "Contexte, ordre du jour et date de réunion")
                                            OutlinedTextField(
                                                value = instanceObjet,
                                                onValueChange = {
                                                    instanceObjet = it.take(5900)
                                                    requestedPreparation = null
                                                },
                                                modifier = Modifier.fillMaxWidth(),
                                                enabled = authenticated && selectedOrganizationId != null && !preparingInstance,
                                                label = { Text("Objet et contexte de la séance") },
                                                placeholder = { Text("Décrivez le projet, la situation, les faits connus et les dates utiles…") },
                                                minLines = 2,
                                                shape = RoundedCornerShape(14.dp)
                                            )
                                            Spacer(Modifier.height(8.dp))
                                            OutlinedTextField(
                                                value = instanceAgenda,
                                                onValueChange = {
                                                    instanceAgenda = it.take(5900)
                                                    requestedPreparation = null
                                                },
                                                modifier = Modifier.fillMaxWidth(),
                                                enabled = authenticated && selectedOrganizationId != null && !preparingInstance,
                                                label = { Text("Ordre du jour et points à examiner") },
                                                placeholder = { Text("Collez les points de l'ordre du jour, les questions soumises au vote et les documents annoncés…") },
                                                minLines = 3,
                                                shape = RoundedCornerShape(14.dp)
                                            )
                                            Text(
                                                "Les deux champs sont transmis ensemble à la préparation juridique.",
                                                color = Color(0xFF62768A),
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                            OutlinedTextField(
                                                    value = sessionDate,
                                                    onValueChange = {
                                                        sessionDate = it
                                                        requestedPreparation = null
                                                    },
                                                    modifier = Modifier.fillMaxWidth(),
                                                    enabled = authenticated && selectedOrganizationId != null && !preparingInstance,
                                                    label = { Text("Date de séance (facultatif)") },
                                                    placeholder = { Text("AAAA-MM-JJ") },
                                                    isError = !sessionDateValid,
                                                    singleLine = true,
                                                    shape = RoundedCornerShape(14.dp)
                                                )
                                            if (!sessionDateValid) {
                                                Text("Saisissez une date réelle au format AAAA-MM-JJ.", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                                            }
                                            if (selectedInstance == "CST" || selectedInstance == "F3SCT") {
                                                Text(
                                                    "La date permet de calculer les délais réglementaires de réunion du CST ou de la formation spécialisée.",
                                                    color = Color(0xFF62768A),
                                                    style = MaterialTheme.typography.bodySmall
                                                )
                                            }
                                            Spacer(Modifier.height(8.dp))
                                            Button(
                                                onClick = {
                                                    val preparationInput = currentPreparationInput
                                                    selectedInstance?.let {
                                                        requestedPreparation = Triple(it, preparationInput, sessionDate.trim())
                                                        onPrepareInstance(it, preparationInput, sessionDate.trim().ifBlank { null })
                                                    }
                                                },
                                                enabled = authenticated && selectedOrganizationId != null &&
                                                    (instanceObjet.isNotBlank() || instanceAgenda.isNotBlank()) && sessionDateValid && !preparingInstance,
                                                modifier = Modifier.fillMaxWidth(),
                                                colors = ButtonDefaults.buttonColors(containerColor = SteelBlue),
                                                shape = RoundedCornerShape(14.dp)
                                            ) {
                                                Text(if (preparingInstance) "Préparation en cours…" else "Préparer avec JURIS")
                                            }
                                            InstanceStep("2", "Examiner la préparation", "Résultats, sources et approfondissement avec Juris")
                                            if (!preparingInstance && !currentPreparationMatches && instancePreparation.isBlank()) {
                                                Text("Lancez la préparation pour consulter les résultats ici.", color = Color(0xFF52677C),
                                                    style = MaterialTheme.typography.bodySmall)
                                            }
                                            if (!preparingInstance && instancePreparation.isNotBlank() && !currentPreparationMatches) {
                                                Text(
                                                    "La préparation précédente ne correspond plus au dossier actuel. Relancez la préparation avant de l'approfondir avec JURIS.",
                                                    color = Color(0xFF8A5A16),
                                                    style = MaterialTheme.typography.bodySmall
                                                )
                                            }
                                            if (currentPreparationMatches) {
                                                Card(
                                                    modifier = Modifier.fillMaxWidth(),
                                                    colors = CardDefaults.cardColors(containerColor = Color.White),
                                                    border = androidx.compose.foundation.BorderStroke(1.dp, Border),
                                                    shape = RoundedCornerShape(16.dp)
                                                ) {
                                                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                                        Text("Résultat de la préparation", color = Navy, fontWeight = FontWeight.Bold)
                                                        InstancePreparationContent(instancePreparation)
                                                        Button(
                                                            onClick = {
                                                                if (currentPreparationMatches) {
                                                                    onSendQuestion(buildJurisInstancePrompt(instancePreparation), emptyList())
                                                                    instancePanelOpen = false
                                                                }
                                                            },
                                                            enabled = authenticated && selectedOrganizationId != null && !sending,
                                                            modifier = Modifier.fillMaxWidth(),
                                                            colors = ButtonDefaults.buttonColors(containerColor = SteelBlue)
                                                        ) { Text(if (sending) "JURIS analyse…" else "Approfondir cette préparation avec JURIS") }
                                                    }
                                                }
                                            }
                                            InstanceStep("3", "Enregistrer la séance", "Intitulé, notes et dossier de travail")
                                            OutlinedTextField(
                                                value = sessionTitle,
                                                onValueChange = { sessionTitle = it.take(200) },
                                                modifier = Modifier.fillMaxWidth(),
                                                label = { Text("Intitulé du dossier") },
                                                placeholder = { Text("Ex. : séance CST – organisation du temps de travail") },
                                                singleLine = true,
                                                shape = RoundedCornerShape(14.dp)
                                            )
                                            OutlinedTextField(
                                                value = sessionMinutes,
                                                onValueChange = { sessionMinutes = it },
                                                modifier = Modifier.fillMaxWidth(),
                                                label = { Text("Compte rendu / notes de séance") },
                                                placeholder = { Text("Notes de travail, décisions, réserves et suites à donner…") },
                                                minLines = 3,
                                                shape = RoundedCornerShape(14.dp)
                                            )
                                            Button(
                                                onClick = {
                                                    val code = selectedInstance ?: return@Button
                                                    val title = sessionTitle.trim().ifBlank { "$code — ${instanceObjet.trim().ifBlank { instanceAgenda.trim() }.take(150)}" }
                                                    // Save a draft if no matching preparation exists, never the previous dossier.
                                                    val preparationToSave = if (currentPreparationMatches) {
                                                        instancePreparation
                                                    } else {
                                                        JSONObject()
                                                            .put("instance", if (code == "F3SCT") "FS" else code)
                                                            .put("objet", currentPreparationInput.ifBlank { title })
                                                            .put("legal_conclusion", false)
                                                            .put("notice", "Brouillon : préparation juridique non effectuée ou à actualiser.")
                                                            .toString()
                                                    }
                                                    onSaveSession(code, title, sessionDate, sessionMinutes, preparationToSave)
                                                },
                                                enabled = authenticated && selectedOrganizationId != null &&
                                                    (sessionTitle.isBlank() || sessionTitle.trim().length >= 3) &&
                                                    (sessionTitle.trim().length >= 3 || instanceObjet.trim().length >= 3 || instanceAgenda.trim().length >= 3) && sessionDateValid && !savingSession && !preparingInstance,
                                                modifier = Modifier.fillMaxWidth(),
                                                colors = ButtonDefaults.buttonColors(containerColor = SteelBlue),
                                                shape = RoundedCornerShape(14.dp)
                                            ) {
                                                Text(if (savingSession) "Enregistrement…" else "Enregistrer le dossier de séance")
                                            }
                                        }
                                        if (authenticated) {
                                            Spacer(Modifier.height(18.dp))
                                            var sessionsExpanded by remember(selectedInstance) { mutableStateOf(false) }
                                            Row(
                                                modifier = Modifier.fillMaxWidth(),
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.SpaceBetween
                                            ) {
                                                Column(Modifier.weight(1f)) {
                                                    Text("Mes dossiers de séance", color = Navy, fontWeight = FontWeight.SemiBold)
                                                    Text("${visibleSessions.size} dossier(s) enregistré(s)", color = Color(0xFF52677C), fontSize = 12.sp)
                                                }
                                                TextButton(onClick = onRefreshSessions) { Text("Actualiser", color = SteelBlue) }
                                            }
                                            if (visibleSessions.isNotEmpty()) {
                                                TextButton(onClick = { sessionsExpanded = !sessionsExpanded }) {
                                                    Text(if (sessionsExpanded) "Masquer les dossiers" else "Afficher les dossiers", color = SteelBlue)
                                                }
                                            }
                                            if (visibleSessions.isEmpty()) {
                                                Text("Aucun dossier de séance enregistré pour cette instance dans cette organisation.", color = Color(0xFF62768A), style = MaterialTheme.typography.bodySmall)
                                            } else if (sessionsExpanded) {
                                                visibleSessions.take(20).forEach { saved ->
                                                    Card(
                                                        onClick = { openedSession = saved },
                                                        modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                                                        colors = CardDefaults.cardColors(containerColor = Color.White),
                                                        border = androidx.compose.foundation.BorderStroke(1.dp, Border),
                                                        shape = RoundedCornerShape(14.dp)
                                                    ) {
                                                        Column(Modifier.padding(13.dp)) {
                                                            Text(saved.instanceCode + " — " + saved.title, color = Navy, fontWeight = FontWeight.SemiBold)
                                                            Text(
                                                                "Date : " + (saved.meetingDate ?: "à fixer") + " · " + saved.meetingStatus,
                                                                color = Color(0xFF62768A),
                                                                style = MaterialTheme.typography.bodySmall
                                                            )
                                                            if (saved.minutes.isNotBlank()) {
                                                                Text(saved.minutes.take(260), color = Navy, style = MaterialTheme.typography.bodySmall)
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }

                }
            },
            confirmButton = { TextButton(onClick = { instancePanelOpen = false }) { Text("Fermer") }
            }
        )
    }

    if (benchmarkPanelOpen && !administrationEdition && authenticated) {
        var referenceId by remember(selectedOrganizationId, benchmarkDataset) { mutableStateOf<String?>(null) }
        var candidateId by remember(selectedOrganizationId, benchmarkDataset) { mutableStateOf<String?>(null) }
        LaunchedEffect(benchmarkProgress.comparison) {
            benchmarkProgress.comparison?.let { referenceId = it.referenceId; candidateId = it.candidateId }
        }
        AlertDialog(
            onDismissRequest = { benchmarkPanelOpen = false },
            title = { Text("Benchmark juridique FPT", color = Navy) },
            text = {
                Column(
                    modifier = Modifier.fillMaxWidth().heightIn(max = 540.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    if (!benchmarkProgress.running) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            FilterChip(
                                selected = benchmarkDataset == FptBenchmarkDataset.GEMINI_30,
                                onClick = { onBenchmarkDatasetChange(FptBenchmarkDataset.GEMINI_30) },
                                label = { Text("Gemini · 30") },
                            )
                            FilterChip(
                                selected = benchmarkDataset == FptBenchmarkDataset.STANDARD_100,
                                onClick = { onBenchmarkDatasetChange(FptBenchmarkDataset.STANDARD_100) },
                                label = { Text("Historique · 100") },
                            )
                        }
                    }
                    val gemini30 = benchmarkDataset == FptBenchmarkDataset.GEMINI_30
                    Text(if (gemini30)
                        "30 questions FPT de référence, sans Solon. Les réponses de référence restent hors de l'application. Le quota du compte s'applique."
                    else "Chaque campagne utilise les mêmes 100 questions et le quota Juris du compte. A/B collecte 200 réponses. Démarrez le worker Termux avant Solon ON ou A/B.", color = Navy)
                    if (benchmarkProgress.running) {
                        androidx.compose.material3.LinearProgressIndicator(
                            progress = { benchmarkProgress.completed.toFloat() / benchmarkProgress.total },
                            modifier = Modifier.fillMaxWidth()
                        )
                        Text("${benchmarkProgress.completed} / ${benchmarkProgress.total} réponses recueillies", color = Navy)
                    }
                    if (!benchmarkProgress.available) {
                        Text("Accès fondateur non confirmé.", color = Color(0xFFB04626))
                    }
                    if (benchmarkProgress.message.isNotBlank()) {
                        Text(benchmarkProgress.message, style = MaterialTheme.typography.bodySmall)
                    }
                    if (benchmarkProgress.available && !benchmarkProgress.running) {
                        Button(onClick = onStartBenchmark, modifier = Modifier.fillMaxWidth()) {
                            if (gemini30) Text("Lancer les 30 questions") else Text("Sans Solon · 100 questions")
                        }
                        if (!gemini30) {
                            Button(onClick = { onStartSolonBenchmark(FptBenchmarkMode.ON) }, modifier = Modifier.fillMaxWidth()) {
                                Text("Avec Solon · 100 questions")
                            }
                            Button(onClick = { onStartSolonBenchmark(FptBenchmarkMode.AB) }, modifier = Modifier.fillMaxWidth()) {
                                Text("Comparaison A/B · 200 réponses")
                            }
                        }
                        TextButton(onClick = onImportBenchmark) { Text("Importer une campagne JSON") }
                        if (benchmarkProgress.campaigns.isNotEmpty()) {
                            Text("Historique des campagnes", color = Navy, fontWeight = FontWeight.SemiBold)
                        }
                        for (campaign in benchmarkProgress.campaigns) {
                            Card(modifier = Modifier.fillMaxWidth()) {
                                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                    val date = campaign.startedAt.atZone(ZoneId.systemDefault()).format(
                                        DateTimeFormatter.ofPattern("d MMM yyyy 'à' HH:mm", Locale.FRANCE)
                                    )
                                    val state = buildList {
                                        add(if (campaign.metrics.responses == benchmarkDataset.total) "Terminée" else "À reprendre")
                                        if (campaign.archived) add("Archivée")
                                        if (campaign.imported) add("Importée")
                                    }
                                    Text("$date · " + state.joinToString(" · "), color = Navy, fontWeight = FontWeight.SemiBold)
                                    Text("Mode Solon · " + campaign.solonMode.name, style = MaterialTheme.typography.bodySmall)
                                    Text("${campaign.metrics.responses}/${benchmarkDataset.total} réponses", style = MaterialTheme.typography.bodySmall)
                                    Text("Backend · " + campaign.revisions.joinToString { it.take(12) }.ifBlank { "Non renseigné" },
                                        style = MaterialTheme.typography.bodySmall)
                                    Text("Version APK · " + campaign.apkVersions.joinToString().ifBlank { "Non renseignée" },
                                        style = MaterialTheme.typography.bodySmall)
                                    Text("Modèle de génération · " + campaign.models.joinToString().ifBlank { "Non renseigné" },
                                        style = MaterialTheme.typography.bodySmall)
                                    BenchmarkMetricsSummary(campaign.metrics)
                                    TextButton(onClick = { onExportBenchmark(campaign.id) }) {
                                        Text("Exporter le JSON")
                                    }
                                    if (campaign.metrics.responses < benchmarkDataset.total) {
                                        TextButton(onClick = { onResumeBenchmark(campaign.id) }) {
                                            Text("Reprendre le benchmark")
                                        }
                                    }
                                    if (benchmarkProgress.campaigns.size >= 2 && campaign.metrics.responses > 0) {
                                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                            FilterChip(
                                                selected = referenceId == campaign.id,
                                                onClick = {
                                                    referenceId = if (referenceId == campaign.id) null else campaign.id
                                                    if (referenceId == candidateId) candidateId = null
                                                },
                                                label = { Text("Référence") },
                                            )
                                            FilterChip(
                                                selected = candidateId == campaign.id,
                                                onClick = {
                                                    candidateId = if (candidateId == campaign.id) null else campaign.id
                                                    if (candidateId == referenceId) referenceId = null
                                                },
                                                label = { Text("À comparer") },
                                            )
                                        }
                                    }
                                }
                            }
                        }
                        val reference = referenceId
                        val candidate = candidateId
                        if (reference != null && candidate != null) {
                            TextButton(onClick = { onCompareBenchmarks(reference, candidate) }) {
                                Text("Comparer les campagnes")
                            }
                            benchmarkProgress.comparison?.takeIf {
                                it.referenceId == reference && it.candidateId == candidate
                            }?.let { comparison ->
                                Text("${comparison.pairedQuestions} questions communes", color = Navy, fontWeight = FontWeight.SemiBold)
                                if (comparison.pairedQuestions > 0) {
                                    Text("Référence", color = Navy)
                                    BenchmarkMetricsSummary(comparison.reference)
                                    Text("Campagne comparée", color = Navy)
                                    BenchmarkMetricsSummary(comparison.candidate)
                                    comparison.medianDeltaMs?.let {
                                        Text("Variation médiane par question · " + String.format(Locale.FRANCE, "%+.2f s", it / 1000.0))
                                    }
                                }
                            }
                        }
                        Text("Les statuts et les délais sont des mesures logicielles. Une revue juridique est nécessaire pour évaluer la fiabilité.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            },
            confirmButton = {
                if (benchmarkProgress.running) {
                    TextButton(onClick = onStopBenchmark) { Text("Arrêter après cette réponse") }
                }
            },
            dismissButton = {
                TextButton(onClick = { benchmarkPanelOpen = false }) { Text("Fermer") }
            }
        )
    }

    if (welcomeOpen) {
        JurisWelcome(onContinue = {
            markWelcomeSeen(context)
            welcomeOpen = false
        })
    }

    if (territorySetupOpen && activeTerritoryScope != null && !welcomeOpen) {
        androidx.compose.runtime.key(activeTerritoryScope) {
            TerritorySetupDialog(
                scope = activeTerritoryScope,
                initial = territoryChoice,
                onSaved = {
                    territoryChoice = it
                    territorySetupOpen = false
                    if (publicService == "FPT" && chatTranscript.isEmpty() && !sending) {
                        onEmployerChange(it.knownEmployerCode())
                    }
                },
                onDismiss = { territorySetupOpen = false },
                required = needsTerritory
            )
        }
    }

    if (tutorialOpen && !territorySetupOpen && !welcomeOpen && !needsTerritory && !administrationEdition && !contextPanelOpen) {
        androidx.compose.runtime.key(activeTerritoryScope) {
            JurisTutorial(
                onDismiss = {
                    activeTerritoryScope?.let { markTutorialSeen(context, it) }
                    tutorialOpen = false
                }
            )
        }
    }

    if (contextPanelOpen && !administrationEdition) {
        AlertDialog(
            onDismissRequest = { contextPanelOpen = false },
            title = { Text("Paramètres de l’espace", color = Navy) },
            text = {
                Column(
                    modifier = Modifier.fillMaxWidth().heightIn(max = 560.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                                        Spacer(Modifier.height(18.dp))
                                        Text(
                                            if (publicService == "FPT") "Fonction publique territoriale"
                                            else "Ancienne discussion · $publicService",
                                            modifier = Modifier.fillMaxWidth(), color = Navy, fontWeight = FontWeight.SemiBold
                                        )
                                        if (activeTerritoryScope != null) {
                                            Text(
                                                territoryChoice?.let { "Commune de travail : ${it.commune.name} · ${it.department.code}" }
                                                    ?: "Commune de travail non renseignée",
                                                color = Navy
                                            )
                                            territoryChoice?.let {
                                                Text("Employeur déclaré : ${it.employerName.ifBlank { "Non renseigné" }}", color = Navy)
                                            }
                                            TextButton(onClick = {
                                                contextPanelOpen = false
                                                territorySetupOpen = true
                                            }) { Text("Modifier ma commune et mon employeur", color = SteelBlue) }
                                        }
                                        if (publicService == "FPT") {
                                            var employerMenuExpanded by remember { mutableStateOf(false) }
                                            val employerLabels = mapOf(
                                                "NATIONAL" to "National / non précisé",
                                                "VILLE_SAINT_ETIENNE" to "Ville de Saint-Étienne",
                                                "SAINT_ETIENNE_METROPOLE" to "Saint-Étienne Métropole"
                                            )
                                            TextButton(onClick = { employerMenuExpanded = true }) {
                                                Text("Employeur : ${employerLabels[employer] ?: employer}", color = SteelBlue)
                                            }
                                            DropdownMenu(expanded = employerMenuExpanded, onDismissRequest = { employerMenuExpanded = false }) {
                                                employerLabels.forEach { (code, label) ->
                                                    DropdownMenuItem(
                                                        text = { Text(label) },
                                                        onClick = { onEmployerChange(code); employerMenuExpanded = false }
                                                    )
                                                }
                                            }
                                        } else {
                                            OutlinedTextField(
                                                value = employerDetails,
                                                onValueChange = onEmployerDetailsChange,
                                                modifier = Modifier.fillMaxWidth(),
                                                label = { Text(if (publicService == "FPE") "Ministère ou administration (facultatif)" else "Établissement hospitalier (facultatif)") },
                                                placeholder = { Text(if (publicService == "FPE") "Ministère, rectorat, préfecture…" else "Centre hospitalier, CHU…") },
                                                singleLine = true,
                                                shape = RoundedCornerShape(14.dp)
                                            )
                                        }
                                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                                            Checkbox(checked = confirmLocalDocumentAiTransfer, onCheckedChange = onConfirmLocalDocumentAiTransferChange)
                                            Text(
                                                "Autoriser, pour cette demande, la transmission d'extraits de documents locaux au fournisseur IA",
                                                color = Color(0xFF52677C),
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                        }
                                        if (authenticated) {
                                            var organizationMenuExpanded by remember { mutableStateOf(false) }
                                            val selectedOrganization = organizations.firstOrNull { it.id == selectedOrganizationId }
                                            Text(
                                                if (selectedOrganization == null) "Aucune organisation active disponible" else "Espace : ${selectedOrganization.displayName}",
                                                modifier = Modifier.fillMaxWidth(),
                                                color = Navy,
                                                style = MaterialTheme.typography.bodyMedium,
                                                fontWeight = FontWeight.SemiBold
                                            )
                                            if (organizations.size > 1) {
                                                TextButton(onClick = { organizationMenuExpanded = true }) {
                                                    Text("Changer d'organisation", color = SteelBlue)
                                                }
                                                DropdownMenu(
                                                    expanded = organizationMenuExpanded,
                                                    onDismissRequest = { organizationMenuExpanded = false }
                                                ) {
                                                    organizations.forEach { organization ->
                                                        DropdownMenuItem(
                                                            text = { Text(organization.displayName) },
                                                            onClick = {
                                                                onSelectOrganization(organization.id)
                                                                organizationMenuExpanded = false
                                                            }
                                                        )
                                                    }
                                                }
                                            }
                                        }
                }
            },
            confirmButton = { TextButton(onClick = { contextPanelOpen = false }) { Text("Terminer") } }
        )
    }

                        openedSession?.let { session ->
                            AlertDialog(
                                onDismissRequest = { openedSession = null },
                                title = {
                                    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                        Text(session.instanceCode + " — " + session.title, color = Navy)
                                        Text("Dossier de séance complet", color = SteelBlue, style = MaterialTheme.typography.labelMedium)
                                    }
                                },
                                text = {
                                    Column(
                                        modifier = Modifier.fillMaxWidth().heightIn(max = 520.dp).verticalScroll(rememberScrollState()),
                                        verticalArrangement = Arrangement.spacedBy(12.dp)
                                    ) {
                                        Text("Date de séance : " + (session.meetingDate ?: "à fixer"), color = Navy)
                                        Text("Statut : " + session.meetingStatus, color = Navy)
                                        SessionItemsSection("Ordre du jour", session.agenda)
                                        if (session.preparation.isNotBlank()) {
                                            Text("Préparation enregistrée", color = Navy, fontWeight = FontWeight.SemiBold)
                                            InstancePreparationContent(session.preparation)
                                        } else {
                                            Text("Aucune préparation juridique n'est enregistrée dans ce dossier.", color = Color(0xFF8A5A16), style = MaterialTheme.typography.bodySmall)
                                        }
                                        SessionItemsSection("Questions à traiter", session.questions)
                                        SessionItemsSection("Documents associés", session.documents)
                                        Text("Compte rendu / notes de séance", color = SteelBlue, fontWeight = FontWeight.SemiBold)
                                        Text(session.minutes.ifBlank { "Aucun compte rendu ou note n'a encore été saisi." }, color = Navy)
                                        SessionItemsSection("Actions à suivre", session.actionItems)
                                        Text("Identifiant du dossier : " + session.id, color = Color(0xFF62768A), style = MaterialTheme.typography.labelSmall)
                                    }
                                },
                                confirmButton = {
                                    TextButton(onClick = { openedSession = null }) { Text("Fermer") }
                                }
                            )
                        }

}

@Composable
private fun AdminLanding() {
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Text("Pilotage de Dikévia", color = Navy, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text(
            "Gestion des utilisateurs, collectivités, droits et abonnements.",
            color = Color(0xFF52677C),
            style = MaterialTheme.typography.bodyMedium
        )
        listOf(
            "Utilisateurs et accès" to "Comptes, invitations et rôles",
            "Collectivités" to "Organisations et rattachements",
            "Abonnements" to "Offres, droits et facturation",
            "Supervision" to "Disponibilité et activité du service"
        ).forEach { (title, subtitle) ->
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = Color.White),
                border = androidx.compose.foundation.BorderStroke(1.dp, Border),
                shape = RoundedCornerShape(16.dp)
            ) {
                Column(Modifier.padding(16.dp)) {
                    Text(title, color = Navy, fontWeight = FontWeight.SemiBold)
                    Text(subtitle, color = Color(0xFF62768A), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        Text(
            "L'administration ne donne pas accès au chatbot juridique des agents.",
            color = Color(0xFF62768A),
            style = MaterialTheme.typography.bodySmall
        )
    }
}


@Composable
private fun BenchmarkMetricsSummary(metrics: FptBenchmarkMetrics) {
    fun seconds(value: Long?) = value?.let { String.format(Locale.FRANCE, "%.2f s", it / 1000.0) } ?: "–"
    val style = MaterialTheme.typography.bodySmall
    Text("Latence moyenne ${seconds(metrics.averageMs)} · médiane ${seconds(metrics.medianMs)} · p95 ${seconds(metrics.p95Ms)}", style = style)
    Text("${metrics.abstentions} abstention(s) · ${metrics.clientTimeouts} délai(s) réseau", style = style)
    Text("Délais serveur · ${metrics.serverTimeouts}/${metrics.knownServerTimeouts} mesurés", style = style)
    if (metrics.solonStatuses.isNotEmpty()) {
        val accepted = metrics.solonStatuses["RANKING_ACCEPTED"] ?: 0
        Text("Solon · $accepted/${metrics.responses} classements acceptés · moyenne ${seconds(metrics.solonAverageMs)}", style = style)
        Text(metrics.solonStatuses.entries.joinToString(" · ") { "${it.key}: ${it.value}" }, style = style)
    }
    if (metrics.retrievalModes.isNotEmpty()) {
        val modes = metrics.retrievalModes.entries.joinToString(" · ") { (mode, count) ->
            val label = when (mode) {
                "HYBRID" -> "Hybride"
                "SEMANTIC_VECTOR" -> "Sémantique vectorielle"
                "LEXICAL" -> "Lexical"
                "LEXICAL_FALLBACK" -> "Secours lexical"
                "NOT_RUN" -> "Index non interrogé"
                else -> "Non renseigné"
            }
            "$label $count"
        }
        Text(modes, style = style)
    }
}
