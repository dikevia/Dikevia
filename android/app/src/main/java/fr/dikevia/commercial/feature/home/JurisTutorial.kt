package fr.dikevia.commercial.feature.home

import android.content.Context
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import fr.dikevia.commercial.designsystem.InteractiveJurisOrb
import fr.dikevia.commercial.designsystem.JurisOrbState

// A local UI preference, not a server authorization or a legal workflow.
private const val GUIDE_VERSION = "v2"
internal fun welcomeSeen(context: Context): Boolean =
    context.getSharedPreferences("juris_tutorial", Context.MODE_PRIVATE).getBoolean("welcome:v2", false)

internal fun markWelcomeSeen(context: Context) {
    context.getSharedPreferences("juris_tutorial", Context.MODE_PRIVATE)
        .edit().putBoolean("welcome:v2", true).apply()
}

@Composable
internal fun JurisWelcome(onContinue: () -> Unit) {
    Dialog(onDismissRequest = {}, properties = androidx.compose.ui.window.DialogProperties(
        usePlatformDefaultWidth = false, dismissOnBackPress = false, dismissOnClickOutside = false
    )) {
        Surface(modifier = Modifier.fillMaxSize(), color = JurisVisuals.Background,
            contentColor = JurisVisuals.Text) {
            Column(Modifier.fillMaxSize().padding(24.dp).verticalScroll(rememberScrollState()),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center) {
                InteractiveJurisOrb(state = JurisOrbState.READY, diameter = 180.dp, onDoubleTap = {})
                Spacer(Modifier.height(24.dp))
                Text("Bonjour, je suis Juris.", fontSize = 26.sp, fontWeight = FontWeight.SemiBold,
                    textAlign = TextAlign.Center)
                Spacer(Modifier.height(12.dp))
                Text("Je suis votre assistant juridique dédié au travail syndical dans la fonction publique territoriale. Je vous accompagne dans vos recherches, vos dossiers de défense et la préparation de vos instances.",
                    fontSize = 16.sp, lineHeight = 24.sp, color = JurisVisuals.Muted, textAlign = TextAlign.Center)
                Spacer(Modifier.height(12.dp))
                Text("Vous restez décisionnaire. Commençons par configurer votre espace de travail.",
                    fontSize = 14.sp, color = JurisVisuals.Muted, textAlign = TextAlign.Center)
                Spacer(Modifier.height(28.dp))
                Button(onClick = onContinue, colors = ButtonDefaults.buttonColors(
                    containerColor = JurisVisuals.Accent, contentColor = JurisVisuals.Background)) {
                    Text("Commençons")
                }
            }
        }
    }
}
internal fun tutorialSeen(context: Context, scope: String): Boolean =
    context.getSharedPreferences("juris_tutorial", Context.MODE_PRIVATE)
        .getBoolean("$GUIDE_VERSION:$scope", false)

internal fun markTutorialSeen(context: Context, scope: String) {
    context.getSharedPreferences("juris_tutorial", Context.MODE_PRIVATE)
        .edit().putBoolean("$GUIDE_VERSION:$scope", true).apply()
}

private data class GuidePage(val title: String, val description: String)

private val guidePages = listOf(
    GuidePage("Bienvenue dans Dikévia", "Juris accompagne votre travail syndical dans la fonction publique territoriale. Essayez les commandes ci-dessous : aucun échange réel ne sera envoyé."),
    GuidePage("Ouvrir les outils syndicaux", "Effectuez un double appui sur la sphère, ou utilisez le bouton Modules."),
    GuidePage("Poser une question", "Décrivez les faits, le statut de l’agent et les dates utiles. Juris vous aide à examiner les textes et les démarches."),
    GuidePage("Consulter les références", "Ouvrez les sources citées sous une réponse et contrôlez leur applicabilité à la situation."),
    GuidePage("Préparer un dossier ou une séance", "Ouvrez Dossiers pour constituer un dossier depuis une discussion, ou choisissez CST, CAP, CCP ou F3SCT pour préparer une séance."),
    GuidePage("Joindre une pièce en sécurité", "Ajoutez les documents nécessaires et contrôlez leur contenu. L'envoi des pièces exige votre autorisation. Ne transmettez que les informations nécessaires."),
    GuidePage("Vous pouvez commencer", "Relisez les conclusions et les sources avant toute utilisation. Vous restez décisionnaire. Retrouvez ce guide dans le menu latéral.")
)

@Composable
internal fun JurisTutorial(onDismiss: () -> Unit) {
    var page by remember { mutableStateOf(0) }
    var orbOpened by remember { mutableStateOf(false) }
    var example by remember { mutableStateOf("") }
    var sourcesOpened by remember { mutableStateOf(false) }
    var selectedTool by remember { mutableStateOf<String?>(null) }
    var sampleConsent by remember { mutableStateOf(false) }
    val current = guidePages[page]
    Dialog(onDismissRequest = onDismiss) {
        Surface(color = JurisVisuals.Background, contentColor = JurisVisuals.Text,
            shape = RoundedCornerShape(24.dp), border = BorderStroke(1.dp, JurisVisuals.Stroke)) {
            Column(
                Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(18.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Text("GUIDE DE PRISE EN MAIN · ${page + 1}/${guidePages.size}",
                    color = JurisVisuals.Accent, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                LinearProgressIndicator(
                    progress = { (page + 1).toFloat() / guidePages.size },
                    modifier = Modifier.fillMaxWidth(),
                    color = JurisVisuals.Accent, trackColor = JurisVisuals.Stroke
                )
                Text(current.title, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                Text(current.description, color = JurisVisuals.Muted, fontSize = 14.sp, lineHeight = 21.sp)
                when (page) {
                    1 -> Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                        InteractiveJurisOrb(state = JurisOrbState.READY, diameter = 104.dp,
                            onDoubleTap = { orbOpened = true })
                        TextButton(onClick = { orbOpened = true }) { Text("Modules", color = JurisVisuals.Accent) }
                        if (orbOpened) Text("Menu ouvert : Dossiers, Pièces, Rédaction, Bibliothèque et instances.",
                            textAlign = TextAlign.Center, color = JurisVisuals.Text, fontSize = 13.sp)
                    }
                    2 -> {
                        OutlinedTextField(
                            value = example, onValueChange = { example = it.take(500) },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text("Exemple fictif uniquement") },
                            placeholder = { Text("Un agent reçoit une convocation…") },
                            minLines = 2,
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedTextColor = JurisVisuals.Text, unfocusedTextColor = JurisVisuals.Text,
                                focusedLabelColor = JurisVisuals.Accent, unfocusedLabelColor = JurisVisuals.Muted,
                                focusedBorderColor = JurisVisuals.Accent, unfocusedBorderColor = JurisVisuals.Stroke,
                                cursorColor = JurisVisuals.Accent
                            )
                        )
                        TextButton(onClick = {
                            example = "Un agent territorial reçoit une convocation. Quels documents doit-il vérifier ?"
                        }) { Text("Utiliser un exemple", color = JurisVisuals.Accent) }
                        Text("Entraînement uniquement : aucune question n’est transmise.", color = JurisVisuals.Muted, fontSize = 12.sp)
                    }
                    3 -> {
                        TextButton(onClick = { sourcesOpened = !sourcesOpened }) {
                            Text(if (sourcesOpened) "Masquer les références" else "Afficher les références",
                                color = JurisVisuals.Accent)
                        }
                        if (sourcesOpened) {
                            Text("Dans une vraie réponse, les références citées et les autres sources à consulter sont distinguées. Un lien public s’affiche seulement s’il est disponible.",
                                color = JurisVisuals.Text, fontSize = 13.sp)
                        }
                    }
                    4 -> {
                        listOf("Dossiers", "CST", "CAP", "CCP", "F3SCT").forEach { label ->
                            TextButton(onClick = { selectedTool = label }) {
                                Text(if (selectedTool == label) "$label ✓" else label, color = JurisVisuals.Accent)
                            }
                        }
                        selectedTool?.let {
                            Text("Sélection d’entraînement : $it. Aucun dossier réel n’est créé.",
                                color = JurisVisuals.Muted, fontSize = 12.sp)
                        }
                    }
                    5 -> {
                        Text("Exemple : convocation.pdf", color = JurisVisuals.Text)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = sampleConsent, onCheckedChange = { sampleConsent = it })
                            Text("Autorisation fictive de transmission à l’IA", Modifier.weight(1f),
                                color = JurisVisuals.Text, fontSize = 13.sp)
                        }
                        Text(if (sampleConsent) "Dans une demande réelle, l’envoi devient possible si les autres conditions sont réunies."
                            else "Sans autorisation, l’envoi de pièces est bloqué.", color = JurisVisuals.Muted, fontSize = 12.sp)
                    }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { if (page > 0) page-- else onDismiss() }) {
                        Text(if (page > 0) "Précédent" else "Passer", color = JurisVisuals.Muted)
                    }
                    Button(onClick = { if (page == guidePages.lastIndex) onDismiss() else page++ },
                        colors = ButtonDefaults.buttonColors(containerColor = JurisVisuals.Accent,
                            contentColor = JurisVisuals.Background)) {
                        Text(if (page == guidePages.lastIndex) "Terminer" else "Suivant")
                    }
                }
                if (page > 0 && page < guidePages.lastIndex) {
                    TextButton(onClick = onDismiss) { Text("Quitter le guide", color = JurisVisuals.Muted) }
                }
            }
        }
    }
}
