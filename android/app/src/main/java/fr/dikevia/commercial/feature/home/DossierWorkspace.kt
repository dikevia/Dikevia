package fr.dikevia.commercial.feature.home

import androidx.compose.foundation.BorderStroke
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import fr.dikevia.commercial.core.api.DikeviaConversation
import fr.dikevia.commercial.core.api.DikeviaLegalDossier
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
private fun DossierSection(label: String, value: String) {
    if (value.isBlank() || value == "null") return
    Text(label, color = JurisVisuals.Accent, fontWeight = FontWeight.SemiBold)
    SelectionContainer { Text(value, color = JurisVisuals.Text, fontSize = 15.sp, lineHeight = 23.sp) }
}

@Composable
private fun DossierGroup(
    title: String,
    subtitle: String,
    initiallyExpanded: Boolean = false,
    content: @Composable () -> Unit
) {
    var expanded by remember(title) { mutableStateOf(initiallyExpanded) }
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = JurisVisuals.Panel,
        border = BorderStroke(1.dp, JurisVisuals.Stroke)
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(
                onClick = { expanded = !expanded },
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(title, color = JurisVisuals.Text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                        Text(subtitle, color = JurisVisuals.Muted, fontSize = 12.sp)
                    }
                    Text(if (expanded) "−" else "+", color = JurisVisuals.Accent, fontSize = 22.sp)
                }
            }
            if (expanded) {
                HorizontalDivider(color = JurisVisuals.Stroke)
                content()
            }
        }
    }
}

private fun dossierStatusLabel(status: String): String = when (status) {
    "BROUILLON_A_VALIDER" -> "Brouillon à valider"
    "EN_REVISION" -> "En révision"
    "VALIDE_HUMAINEMENT" -> "Validé humainement"
    "CLOTURE" -> "Clôturé"
    else -> status
}

@Composable
internal fun DossierWorkspace(
    conversations: List<DikeviaConversation>,
    loadingHistory: Boolean,
    onRefreshHistory: () -> Unit,
    onLoadDossier: suspend (String, Boolean) -> DikeviaLegalDossier?,
    onDownloadDossierPdf: suspend (String) -> ByteArray,
    onSaveDossier: suspend (DikeviaLegalDossier, Map<String, String>) -> DikeviaLegalDossier,
    canResume: Boolean,
    onResume: (DikeviaConversation, String) -> Unit,
    onDismiss: () -> Unit
) {
    var discussionSearch by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf<DikeviaConversation?>(null) }
    var dossier by remember { mutableStateOf<DikeviaLegalDossier?>(null) }
    var loading by remember { mutableStateOf(false) }
    var checked by remember { mutableStateOf(false) }
    var lastLoadWasCreation by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var exporting by remember { mutableStateOf(false) }
    var exportTarget by remember { mutableStateOf<String?>(null) }
    var exportStatus by remember { mutableStateOf("") }
    var editing by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var drafts by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var saveStatus by remember { mutableStateOf("") }
    val baseFields = listOf(
        Triple("Titre", "title", 160), Triple("Employeur", "employer", 180),
        Triple("Objectif", "objective", 5000), Triple("Situation de l’agent", "facts_summary", 20000),
        Triple("Chronologie", "chronology", 20000),
        Triple("Préparation de l’instance", "instance_preparation", 20000),
        Triple("Plan d’action", "action_plan", 10000), Triple("Conclusion", "conclusion", 10000)
    )
    val worksheetFields = listOf(
        Triple("Confrontation des pièces", "evidence_comparison", 10000),
        Triple("Matrice de défense", "defense_matrix", 10000),
        Triple("Projet de courrier, de recours ou d’observations", "working_draft", 10000)
    )
    val createPdf = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        val id = exportTarget
        exportTarget = null
        if (uri != null && id != null) {
            scope.launch {
                try {
                    val bytes = onDownloadDossierPdf(id)
                    withContext(Dispatchers.IO) {
                        context.contentResolver.openOutputStream(uri, "wt")?.use { it.write(bytes) }
                            ?: error("Impossible d'écrire le dossier PDF.")
                    }
                    exportStatus = "Dossier PDF enregistré."
                } catch (cancel: CancellationException) {
                    throw cancel
                } catch (failure: Exception) {
                    exportStatus = failure.message ?: "Échec de l'export du dossier."
                } finally {
                    exporting = false
                }
            }
        } else {
            exporting = false
            if (id != null) exportStatus = "Export annulé."
        }
    }
    LaunchedEffect(Unit) { onRefreshHistory() }

    fun load(item: DikeviaConversation, create: Boolean) {
        if (loading) return
        selected = item
        lastLoadWasCreation = create
        editing = false
        drafts = emptyMap()
        saveStatus = ""
        exportStatus = ""
        dossier = null
        checked = false
        error = ""
        loading = true
        scope.launch {
            try {
                dossier = onLoadDossier(item.id, create)
                checked = true
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (failure: Exception) {
                error = failure.message ?: "Impossible d'ouvrir le dossier."
            } finally {
                loading = false
            }
        }
    }

    Dialog(onDismissRequest = { if (!exporting && !editing && !saving) onDismiss() }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(
            modifier = Modifier.widthIn(max = 520.dp).fillMaxWidth().padding(12.dp),
            color = JurisVisuals.Background,
            shape = RoundedCornerShape(24.dp),
            border = BorderStroke(1.dp, JurisVisuals.Stroke)
        ) {
            Column(
                Modifier.heightIn(max = 640.dp).verticalScroll(rememberScrollState()).padding(18.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("Dossiers juridiques", modifier = Modifier.weight(1f),
                        color = JurisVisuals.Text, fontSize = 21.sp, fontWeight = FontWeight.Bold)
                    TextButton(onClick = onDismiss, enabled = !exporting && !editing && !saving) { Text("Fermer", color = JurisVisuals.Accent) }
                }
                val item = selected
                if (item == null) {
                    Text("Choisissez une discussion enregistrée pour consulter ou constituer son dossier.",
                        color = JurisVisuals.Muted)
                    TextButton(onClick = onRefreshHistory, enabled = !loadingHistory) {
                        Text("Actualiser les discussions", color = JurisVisuals.Accent)
                    }
                    if (loadingHistory) CircularProgressIndicator(color = JurisVisuals.Accent)
                    val available = conversations.filter { it.messageCount > 0 }
                    if (available.isNotEmpty()) {
                        OutlinedTextField(
                            value = discussionSearch,
                            onValueChange = { discussionSearch = it },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            label = { Text("Rechercher une discussion") },
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedTextColor = JurisVisuals.Text, unfocusedTextColor = JurisVisuals.Text,
                                focusedLabelColor = JurisVisuals.Accent, unfocusedLabelColor = JurisVisuals.Muted,
                                focusedBorderColor = JurisVisuals.Accent, unfocusedBorderColor = JurisVisuals.Stroke,
                                cursorColor = JurisVisuals.Accent
                            )
                        )
                    }
                    val matching = available.filter {
                        it.title.contains(discussionSearch.trim(), ignoreCase = true)
                    }
                    if (available.isNotEmpty() && matching.isEmpty()) {
                        Text("Aucune discussion ne correspond à cette recherche.", color = JurisVisuals.Muted)
                    }
                    if (!loadingHistory && available.isEmpty()) {
                        Text("Aucune discussion enregistrée avec des échanges. Commencez par interroger Juris.",
                            color = JurisVisuals.Muted)
                    }
                    matching.forEach { conversation ->
                        Surface(onClick = { load(conversation, false) }, modifier = Modifier.fillMaxWidth(),
                            color = JurisVisuals.Raised, shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, JurisVisuals.Stroke)) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(conversation.title, color = JurisVisuals.Text, fontWeight = FontWeight.SemiBold)
                                Text("${conversation.messageCount} messages · ${conversation.publicService}",
                                    color = JurisVisuals.Muted, fontSize = 12.sp)
                            }
                        }
                    }
                } else {
                    TextButton(onClick = { selected = null; dossier = null; checked = false; error = "" },
                        enabled = !loading && !exporting && !editing && !saving) { Text("Retour aux discussions", color = JurisVisuals.Accent) }
                    Text(item.title, color = JurisVisuals.Text, fontWeight = FontWeight.Bold)
                    if (loading) CircularProgressIndicator(color = JurisVisuals.Accent)
                    if (error.isNotBlank()) {
                        Text(error, color = JurisVisuals.Muted)
                        TextButton(onClick = { load(item, lastLoadWasCreation) }, enabled = !loading) {
                            Text("Réessayer", color = JurisVisuals.Accent)
                        }
                    }
                    val current = dossier
                    if (!loading && checked && current == null) {
                        Text("Aucun dossier constitué pour cette discussion.", color = JurisVisuals.Muted)
                        Button(onClick = { load(item, true) }) { Text("Constituer le dossier") }
                    }
                    if (current != null) {
                        val content = current.content
                        val editableFields = baseFields + if (current.unionWorkspaceEnabled) worksheetFields else emptyList()
                        Surface(color = JurisVisuals.Raised, shape = RoundedCornerShape(16.dp),
                            modifier = Modifier.fillMaxWidth()) {
                            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(dossierStatusLabel(content.optString("status")), color = JurisVisuals.Accent,
                                    fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                                Text(content.optString("title").ifBlank { item.title }, color = JurisVisuals.Text,
                                    fontSize = 20.sp, fontWeight = FontWeight.Bold)
                                DossierSection("Employeur", content.optString("employer"))
                                Text("Dernière mise à jour : ${current.updatedAt}", color = JurisVisuals.Muted, fontSize = 12.sp)
                                Text("${content.optJSONArray("legal_analyses")?.length() ?: 0} analyses · " +
                                    "${content.optJSONArray("points_to_verify")?.length() ?: 0} points à vérifier · " +
                                    "${content.optJSONArray("legal_sources")?.length() ?: 0} sources enregistrées",
                                    color = JurisVisuals.Muted, fontSize = 12.sp)
                            }
                        }
                        if (current.unionWorkspaceEnabled) {
                            val capturedCount = content.optInt("conversation_message_count", -1)
                            Text("Le dossier conserve un instantané des échanges. Les nouveaux échanges avec Juris ne sont pas automatiquement incorporés ; relisez et complétez le dossier avant export.",
                                color = JurisVisuals.Muted, fontSize = 13.sp)
                            if (capturedCount >= 0 && item.messageCount > capturedCount) {
                                Text("Des échanges plus récents existent dans cette discussion. Vérifiez-les avant d’utiliser ce dossier.",
                                    color = JurisVisuals.Text, fontWeight = FontWeight.SemiBold)
                            }
                        }
                        if (!editing && content.optString("status") in setOf("BROUILLON_A_VALIDER", "EN_REVISION")) {
                            Button(enabled = !exporting && !loading && !saving && current.updatedAt.isNotBlank(), onClick = {
                                drafts = editableFields.associate { (_, key, _) -> key to content.optString(key, "") }
                                saveStatus = ""
                                editing = true
                            }) { Text("Modifier le dossier") }
                        }
                        if (editing) {
                            Text("Complétez les informations de travail. Les analyses de Juris, les références et le registre de preuves restent intacts.",
                                color = JurisVisuals.Muted, fontSize = 13.sp)
                            editableFields.forEach { (label, key, limit) ->
                                OutlinedTextField(
                                    value = drafts[key].orEmpty(),
                                    onValueChange = { value -> if (value.length <= limit) drafts = drafts + (key to value) },
                                    modifier = Modifier.fillMaxWidth(),
                                    label = { Text(label) },
                                    enabled = !saving,
                                    minLines = if (limit <= 180) 1 else 3,
                                    maxLines = if (limit <= 180) 2 else 8,
                                    isError = drafts[key].orEmpty().length > limit
                                )
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(enabled = !saving && editableFields.all { (_, key, limit) ->
                                    drafts[key].orEmpty().length <= limit
                                }, onClick = {
                                    val changes = drafts.filter { (key, value) -> content.optString(key, "") != value }
                                    if (changes.isEmpty()) {
                                        editing = false
                                        drafts = emptyMap()
                                        saveStatus = "Aucun changement."
                                    } else {
                                        saving = true
                                        saveStatus = ""
                                        scope.launch {
                                            try {
                                                dossier = onSaveDossier(current, changes)
                                                editing = false
                                                drafts = emptyMap()
                                                saveStatus = "Dossier enregistré."
                                            } catch (cancel: CancellationException) {
                                                throw cancel
                                            } catch (failure: Exception) {
                                                saveStatus = failure.message ?: "Échec de l'enregistrement. Vos modifications restent affichées."
                                            } finally {
                                                saving = false
                                            }
                                        }
                                    }
                                }) { Text(if (saving) "Enregistrement…" else "Enregistrer") }
                                TextButton(enabled = !saving, onClick = {
                                    editing = false
                                    drafts = emptyMap()
                                    saveStatus = "Modifications locales abandonnées."
                                }) { Text("Annuler") }
                            }
                        }
                        if (saveStatus.isNotBlank()) Text(saveStatus, color = JurisVisuals.Muted)
                        Button(
                            enabled = !exporting && !loading && !editing && !saving,
                            onClick = {
                                exportStatus = ""
                                exportTarget = current.conversationId
                                exporting = true
                                try {
                                    createPdf.launch("Dikevia-dossier.pdf")
                                } catch (failure: Exception) {
                                    exportTarget = null
                                    exporting = false
                                    exportStatus = "Impossible d'ouvrir le sélecteur de fichiers."
                                }
                            }
                        ) { Text(if (exporting) "Export en cours…" else "Exporter le dossier PDF") }
                        if (exportStatus.isNotBlank()) Text(exportStatus, color = JurisVisuals.Muted)
                        DossierSection("Avertissement", content.optString("warning"))
                        DossierGroup("Synthèse", "Objectif et situation de l’agent", initiallyExpanded = true) {
                            DossierSection("Objectif", content.optString("objective"))
                            DossierSection("Situation de l’agent", content.optString("facts_summary"))
                        }
                        DossierGroup("Chronologie et pièces", "Faits déclarés, preuves et confrontations") {
                            DossierSection("Chronologie", content.optString("chronology"))
                            DossierSection("Pièces et preuves", content.optString("documents_and_evidence"))
                            DossierSection("Confrontation des pièces", content.optString("evidence_comparison"))
                        }
                        DossierGroup("Défense et démarches", "Argumentaire, instance, plan d’action et écrits") {
                            DossierSection("Matrice de défense", content.optString("defense_matrix"))
                            DossierSection("Préparation de l’instance", content.optString("instance_preparation"))
                            DossierSection("Plan d’action", content.optString("action_plan"))
                            DossierSection("Projet de courrier, de recours ou d’observations", content.optString("working_draft"))
                            DossierSection("Conclusion", content.optString("conclusion"))
                        }
                        if (!editing && current.unionWorkspaceEnabled && current.followups.isNotEmpty()) {
                            Text("Reprendre cette discussion avec Juris", color = JurisVisuals.Text, fontWeight = FontWeight.Bold)
                            Text("Choisissez une question à relire avant envoi. Les notes et les pièces du dossier restent ici.",
                                color = JurisVisuals.Muted)
                            current.followups.forEach { (label, question) ->
                                TextButton(enabled = canResume && !exporting && !saving, onClick = {
                                    onResume(item, question)
                                }) { Text(label, color = JurisVisuals.Accent) }
                            }
                            if (!canResume) Text("Terminez d’abord le message ou les pièces en préparation.", color = JurisVisuals.Muted)
                        }
                        val gaps = content.optJSONArray("points_to_verify")
                        DossierGroup("Points à vérifier", "${gaps?.length() ?: 0} points signalés",
                            initiallyExpanded = (gaps?.length() ?: 0) > 0) {
                            if (gaps != null && gaps.length() > 0) {
                                for (i in 0 until gaps.length()) DossierSection("Point à vérifier ${i + 1}", gaps.optString(i))
                            } else {
                                Text("Aucun point enregistré. Cela ne vaut pas validation du dossier.", color = JurisVisuals.Muted)
                            }
                        }
                        val analyses = content.optJSONArray("legal_analyses")
                        DossierGroup("Analyses juridiques", "${analyses?.length() ?: 0} analyses et leurs statuts enregistrés") {
                            if (analyses != null) for (i in 0 until analyses.length()) {
                                val analysis = analyses.optJSONObject(i) ?: continue
                                DossierSection("Analyse ${i + 1} · ${analysis.optString("verification_status")}",
                                    analysis.optString("answer"))
                                val numbers = analysis.optJSONArray("source_numbers")
                                if (numbers != null && numbers.length() > 0) {
                                    DossierSection("Sources de cet échange", (0 until numbers.length()).joinToString { numbers.optString(it) })
                                }
                            }
                        }
                        val sources = content.optJSONArray("legal_sources")
                        DossierGroup("Sources juridiques", "${sources?.length() ?: 0} références enregistrées") {
                            if (sources != null) for (i in 0 until sources.length()) {
                                val source = sources.optJSONObject(i) ?: continue
                                val details = listOf("title", "article", "case_number", "decision_date", "source_id",
                                    "version_id", "source_version_id", "temporal_status", "official_url")
                                    .map { source.optString(it) }.filter { it.isNotBlank() && it != "null" }.distinct()
                                DossierSection("Source enregistrée ${i + 1}", details.joinToString(" · "))
                            }
                        }
                        Text("Document de travail à relire avant utilisation.", color = JurisVisuals.Muted, fontSize = 12.sp)
                    }
                }
            }
        }
    }
}
