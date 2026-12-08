package fr.dikevia.commercial.feature.home

import androidx.compose.foundation.BorderStroke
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
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import fr.dikevia.commercial.core.api.isLegalLibraryDate

@Composable
internal fun LegalLibraryWorkspace(
    canInsert: Boolean,
    onSearch: suspend (String, String?, Boolean) -> JSONObject,
    onInsert: (String) -> Unit,
    onDismiss: () -> Unit
) {
    var query by remember { mutableStateOf("") }
    var date by remember { mutableStateOf("") }
    var caseLaw by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf<JSONObject?>(null) }
    val scope = rememberCoroutineScope()

    fun clearResults() {
        result = null
        selected = null
        error = ""
    }

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(
            modifier = Modifier.widthIn(max = 520.dp).fillMaxWidth().padding(12.dp),
            color = JurisVisuals.Background, shape = RoundedCornerShape(24.dp),
            border = BorderStroke(1.dp, JurisVisuals.Stroke)
        ) {
            Column(
                Modifier.heightIn(max = 650.dp).verticalScroll(rememberScrollState()).padding(18.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("Bibliothèque juridique", modifier = Modifier.weight(1f), color = JurisVisuals.Text,
                        fontSize = 21.sp, fontWeight = FontWeight.Bold)
                    TextButton(onClick = onDismiss) { Text("Fermer", color = JurisVisuals.Accent) }
                }
                Text("Recherche documentaire : les résultats ne constituent pas une conclusion juridique.",
                    color = JurisVisuals.Muted, fontSize = 13.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(selected = !caseLaw, enabled = !loading, onClick = {
                        caseLaw = false; clearResults()
                    }, label = { Text("Corpus interne") })
                    FilterChip(selected = caseLaw, enabled = !loading, onClick = {
                        caseLaw = true; clearResults()
                    }, label = { Text("Jurisprudence PISTE") })
                }
                OutlinedTextField(query, { if (it.length <= 500) { query = it; clearResults() } },
                    Modifier.fillMaxWidth(), enabled = !loading, label = { Text("Article, référence ou sujet") })
                OutlinedTextField(date, { if (it.length <= 10) { date = it; clearResults() } },
                    Modifier.fillMaxWidth(), enabled = !loading, label = { Text("Date de recherche (AAAA-MM-JJ, facultative)") },
                    singleLine = true)
                Text("Utilisez des termes juridiques sans données personnelles.", color = JurisVisuals.Muted, fontSize = 12.sp)
                Button(enabled = !loading && query.trim().length >= 2, onClick = {
                    clearResults()
                    val searchDate = date.trim().ifBlank { null }
                    if (searchDate != null && !isLegalLibraryDate(searchDate)) {
                        error = "Date invalide. Format attendu : AAAA-MM-JJ."
                    } else {
                        loading = true
                        scope.launch {
                            try {
                                result = onSearch(query.trim(), searchDate, caseLaw)
                            } catch (cancel: CancellationException) {
                                throw cancel
                            } catch (failure: Exception) {
                                error = failure.message ?: "Recherche indisponible."
                            } finally {
                                loading = false
                            }
                        }
                    }
                }) { Text(if (loading) "Recherche…" else "Rechercher") }
                if (loading) CircularProgressIndicator(color = JurisVisuals.Accent)
                if (error.isNotBlank()) Text(error, color = JurisVisuals.Muted)
                result?.let { response ->
                    val results = response.optJSONArray("results")
                    val requestedDate = response.optString("requested_date")
                    Text("Date examinée : " + requestedDate + " · " + response.optInt("results_count") + " résultat(s)",
                        color = JurisVisuals.Accent, fontWeight = FontWeight.SemiBold)
                    Text(response.optString("warning"), color = JurisVisuals.Muted, fontSize = 12.sp)
                    if (results == null || results.length() == 0) {
                        Text("Aucun résultat dans cette recherche. Cela ne démontre pas l'absence de droit applicable.",
                            color = JurisVisuals.Muted)
                    }
                    val current = selected
                    if (current != null) {
                        TextButton(onClick = { selected = null }) { Text("Retour aux résultats") }
                        Text(current.optString("title"), color = JurisVisuals.Text, fontWeight = FontWeight.Bold)
                        listOf("Identifiant" to "source_id", "Source" to "source_type",
                            "Référence" to "official_number", "Juridiction" to "jurisdiction",
                            "Date de décision" to "decision_date", "Publication" to "publication_date",
                            "Début de validité enregistré" to "valid_from", "Fin de validité enregistrée" to "valid_to",
                            "Statut de la source" to "source_status", "Statut temporel" to "temporal_status",
                            "Lien de référence" to "official_url").forEach { (label, key) ->
                            val value = current.optString(key, "")
                            if (value.isNotBlank() && value != "null") SelectionContainer {
                                Text(label + " : " + value, color = JurisVisuals.Text, fontSize = 13.sp)
                            }
                        }
                        val excerpt = current.optString("excerpt", "")
                        Text(if (caseLaw) "Métadonnées et extrait éventuel — PISTE" else "Extrait du corpus interne",
                            color = JurisVisuals.Accent, fontWeight = FontWeight.SemiBold)
                        SelectionContainer { Text(excerpt.ifBlank { "Aucun extrait fourni." }, color = JurisVisuals.Text) }
                        Text("Vérifiez la version et le texte intégral avant utilisation.", color = JurisVisuals.Muted, fontSize = 12.sp)
                        Button(enabled = canInsert, onClick = {
                            val reference = current.optString("source_id").take(150)
                            val title = current.optString("title").take(300)
                            onInsert("Recherche et vérifie la source juridique " + reference + " — " + title +
                                ". Sujet : " + query.trim() + ". Date à examiner : " + requestedDate.take(40) +
                                ". Explique sa portée, les conditions, exceptions et limites. Ne présume pas son applicabilité ; contrôle la source et sa version.")
                        }) { Text("Approfondir avec Juris") }
                        Text(if (canInsert) "La demande sera insérée dans la discussion actuelle, sans envoi automatique."
                            else "Une demande existe déjà. Elle ne sera pas remplacée.", color = JurisVisuals.Muted, fontSize = 12.sp)
                    } else if (results != null) {
                        for (i in 0 until minOf(results.length(), 20)) {
                            val item = results.optJSONObject(i) ?: continue
                            Surface(onClick = { selected = item }, modifier = Modifier.fillMaxWidth(),
                                color = JurisVisuals.Raised, shape = RoundedCornerShape(14.dp),
                                border = BorderStroke(1.dp, JurisVisuals.Stroke)) {
                                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text(item.optString("title", "Document"), color = JurisVisuals.Text,
                                        fontWeight = FontWeight.SemiBold)
                                    Text(listOf(item.optString("official_number"), item.optString("source_id"),
                                        item.optString("temporal_status")).filter { it.isNotBlank() && it != "null" }.joinToString(" · "),
                                        color = JurisVisuals.Muted, fontSize = 12.sp)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
