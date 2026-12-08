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

internal enum class DraftingTemplate(val title: String, val structure: String) {
    RECOURS_GRACIEUX("Recours gracieux", "Décision contestée ; faits ; motifs à vérifier ; demande de réexamen"),
    PROTECTION("Protection fonctionnelle", "Situation et qualité de l'agent ; événements ; pièces ; mesures demandées"),
    ENTRETIEN("Contestation d’entretien professionnel", "Entretien et compte rendu ; points contestés ; éléments justificatifs ; demande"),
    PIECES("Demande de communication de pièces", "Dossier concerné ; pièces précisément demandées ; modalité de communication souhaitée"),
    DISCIPLINE("Observations en matière disciplinaire", "Procédure et faits reprochés ; observations ; pièces ; demandes"),
    CST("Intervention ou saisine du CST", "Point à examiner ; contexte collectif ; observations ; questions et propositions"),
    F3SCT("Signalement ou intervention en formation spécialisée", "Situation de travail ; risques observés ; pièces ; mesures et suivi demandés")
}

internal fun buildDraftingRequest(
    template: DraftingTemplate, recipient: String, dates: String, facts: String, objective: String
): String {
    require(recipient.length <= 180 && dates.length <= 300 && facts.length <= 2200 && objective.length <= 700)
    require(facts.isNotBlank() && objective.isNotBlank())
    return buildString {
        appendLine("Prépare un projet de " + template.title + " en droit de la fonction publique, pour relecture humaine.")
        appendLine("Structure souhaitée : " + template.structure + ".")
        appendLine("Destinataire déclaré : " + recipient.trim().ifBlank { "[à compléter]" })
        appendLine("Dates et notification déclarées : " + dates.trim().ifBlank { "[à établir]" })
        appendLine("Faits déclarés : " + facts.trim())
        appendLine("Demande de l'utilisateur : " + objective.trim())
        appendLine("Recherche les fondements applicables au versant sélectionné et à la date des faits.")
        appendLine("Distingue les faits déclarés des faits établis. N'invente aucun fait, délai, qualité du signataire, destinataire ou référence.")
        appendLine("Ne présume pas la recevabilité ni l'applicabilité d'une procédure. Signale les conditions et pièces manquantes.")
        append("Propose un texte modifiable avec champs à compléter, puis les références réellement contrôlées et les réserves utiles. Aucun envoi ni engagement au nom de l'utilisateur.")
    }.also { require(it.length <= 5000) }
}

@Composable
internal fun DraftingWorkspace(
    canInsert: Boolean,
    onInsert: (String) -> Unit,
    onDismiss: () -> Unit
) {
    var template by remember { mutableStateOf<DraftingTemplate?>(null) }
    var recipient by remember { mutableStateOf("") }
    var dates by remember { mutableStateOf("") }
    var facts by remember { mutableStateOf("") }
    var objective by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf(false) }
    val chosen = template
    val ready = chosen != null && facts.isNotBlank() && objective.isNotBlank()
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
                    Text("Rédaction juridique", modifier = Modifier.weight(1f), color = JurisVisuals.Text,
                        fontSize = 21.sp, fontWeight = FontWeight.Bold)
                    TextButton(onClick = onDismiss) { Text("Fermer", color = JurisVisuals.Accent) }
                }
                Text("Préparer un brouillon avec Juris. Vérifiez le destinataire, les dates, les pièces et le droit applicable avant toute utilisation.",
                    color = JurisVisuals.Muted, fontSize = 13.sp)
                if (chosen == null) {
                    DraftingTemplate.entries.forEach { item ->
                        Surface(onClick = { template = item }, modifier = Modifier.fillMaxWidth(),
                            color = JurisVisuals.Raised, shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, JurisVisuals.Stroke)) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(item.title, color = JurisVisuals.Text, fontWeight = FontWeight.SemiBold)
                                Text(item.structure, color = JurisVisuals.Muted, fontSize = 12.sp)
                            }
                        }
                    }
                } else {
                    TextButton(onClick = { template = null; preview = false }) {
                        Text("Choisir un autre gabarit", color = JurisVisuals.Accent)
                    }
                    Text(chosen.title, color = JurisVisuals.Text, fontWeight = FontWeight.Bold)
                    Text(chosen.structure, color = JurisVisuals.Muted)
                    OutlinedTextField(recipient, { if (it.length <= 180) { recipient = it; preview = false } },
                        Modifier.fillMaxWidth(), label = { Text("Destinataire (si connu)") }, singleLine = true)
                    OutlinedTextField(dates, { if (it.length <= 300) { dates = it; preview = false } },
                        Modifier.fillMaxWidth(), label = { Text("Dates / notification (si connues)") }, maxLines = 3)
                    OutlinedTextField(facts, { if (it.length <= 2200) { facts = it; preview = false } },
                        Modifier.fillMaxWidth(), label = { Text("Faits déclarés") }, minLines = 3, maxLines = 8)
                    OutlinedTextField(objective, { if (it.length <= 700) { objective = it; preview = false } },
                        Modifier.fillMaxWidth(), label = { Text("Demande précise") }, minLines = 2, maxLines = 4)
                    Button(onClick = { preview = true }, enabled = ready) { Text("Prévisualiser la demande") }
                    if (preview && ready) {
                        val request = buildDraftingRequest(chosen, recipient, dates, facts, objective)
                        Text("Demande à Juris — pas encore envoyée", color = JurisVisuals.Accent, fontWeight = FontWeight.SemiBold)
                        SelectionContainer { Text(request, color = JurisVisuals.Text, fontSize = 13.sp) }
                        if (!canInsert) Text("Une demande est déjà en cours ou présente dans la zone de saisie. Elle ne sera pas remplacée.",
                            color = JurisVisuals.Muted)
                        else Text("La demande sera placée dans la discussion actuelle. Pour un autre dossier, ouvrez d'abord une nouvelle discussion.",
                            color = JurisVisuals.Muted, fontSize = 12.sp)
                        Button(enabled = canInsert, onClick = { onInsert(request) }) { Text("Insérer dans Juris") }
                    }
                }
            }
        }
    }
}
