package fr.dikevia.commercial.feature.home

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.NavigationDrawerItemDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.BorderStroke
import fr.dikevia.commercial.core.api.DikeviaConversation
import fr.dikevia.commercial.designsystem.InteractiveJurisOrb
import fr.dikevia.commercial.designsystem.JurisOrbState

/**
 * Native-only presentation components. No new services, synthetic search states
 * or duplicate legal assistant are introduced by this design layer.
 */
internal object JurisVisuals {
    val Background = Color(0xFF050B17)
    val Panel = Color(0xFF0D192B)
    val Raised = Color(0xFF12233A)
    val Stroke = Color(0xFF243E58)
    val Accent = Color(0xFF59C8FF)
    val Text = Color(0xFFF0F7FF)
    val Muted = Color(0xFF9BB2C9)
    val User = Color(0xFF173956)
}

@Composable
private fun DrawerSectionLabel(label: String) {
    Text(
        label,
        modifier = Modifier.padding(start = 16.dp, top = 18.dp, bottom = 8.dp),
        color = JurisVisuals.Muted,
        fontSize = 11.sp,
        fontWeight = FontWeight.Bold,
        letterSpacing = 1.4.sp
    )
}

@Composable
private fun DrawerLink(
    title: String,
    subtitle: String? = null,
    iconText: String,
    selected: Boolean = false,
    onClick: () -> Unit
) {
    NavigationDrawerItem(
        label = {
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(title, fontWeight = FontWeight.SemiBold, maxLines = 1)
                if (subtitle != null) {
                    Text(
                        subtitle,
                        color = JurisVisuals.Muted,
                        fontSize = 11.sp,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
        },
        icon = { Text(iconText, color = JurisVisuals.Accent, fontSize = 19.sp) },
        selected = selected,
        onClick = onClick,
        shape = RoundedCornerShape(16.dp),
        colors = NavigationDrawerItemDefaults.colors(
            selectedContainerColor = JurisVisuals.Raised,
            unselectedContainerColor = Color.Transparent,
            selectedTextColor = JurisVisuals.Text,
            unselectedTextColor = JurisVisuals.Text,
            selectedIconColor = JurisVisuals.Accent,
            unselectedIconColor = JurisVisuals.Accent
        ),
        modifier = Modifier.fillMaxWidth()
    )
}

@Composable
internal fun PremiumJurisDrawer(
    selectedInstance: String?,
    history: List<DikeviaConversation>,
    historyLoading: Boolean,
    onClose: () -> Unit,
    onNewChat: () -> Unit,
    onDefense: () -> Unit,
    onContext: () -> Unit,
    showBenchmark: Boolean,
    onBenchmark: () -> Unit,
    onInstance: (String) -> Unit,
    onOpenConversation: (DikeviaConversation) -> Unit,
    onDeleteConversation: (DikeviaConversation) -> Unit,
    onRefreshHistory: () -> Unit,
    territoryLabel: String? = null,
    organizationLabel: String? = null,
    onTutorial: () -> Unit = {}
) {
    ModalDrawerSheet(
        modifier = Modifier.width(320.dp),
        drawerContainerColor = JurisVisuals.Background,
        drawerContentColor = JurisVisuals.Text
    ) {
        Column(
            modifier = Modifier
                .fillMaxHeight()
                .verticalScroll(rememberScrollState())
                .padding(start = 14.dp, end = 14.dp, top = 22.dp, bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f)) {
                    Text("DIKÉVIA", color = JurisVisuals.Accent, fontSize = 11.sp, letterSpacing = 2.sp)
                    Text("Navigation", color = JurisVisuals.Text, fontSize = 23.sp, fontWeight = FontWeight.SemiBold)
                }
                IconButton(onClick = onClose) {
                    Text("×", color = JurisVisuals.Muted, fontSize = 27.sp)
                }
            }

            if (territoryLabel != null || organizationLabel != null) {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = JurisVisuals.Panel),
                    border = BorderStroke(1.dp, JurisVisuals.Stroke)
                ) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("Votre espace syndical", color = JurisVisuals.Accent, fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold)
                        organizationLabel?.let {
                            Text(it, color = JurisVisuals.Text, fontSize = 14.sp,
                                fontWeight = FontWeight.Medium)
                        }
                        territoryLabel?.let {
                            Text(it, color = JurisVisuals.Muted, fontSize = 13.sp)
                        }
                        TextButton(onClick = onContext) {
                            Text("Gérer mes préférences", color = JurisVisuals.Accent, fontSize = 12.sp)
                        }
                    }
                }
            }

            Spacer(Modifier.height(8.dp))
            DrawerLink("Juris", "Assistant juridique territorial", "✦", selectedInstance == null, onClose)
            DrawerLink("Nouvelle discussion", null, "+", onClick = onNewChat)
            DrawerLink("Défense individuelle", "Préparer une situation d'agent", "◇", onClick = onDefense)
            DrawerLink("Paramètres", "Employeur, organisation et confidentialité", "◎", onClick = onContext)
            DrawerLink("Guide de prise en main", "Revoir le tutoriel", "?", onClick = onTutorial)
            if (showBenchmark) {
                DrawerLink(
                    "Benchmark Juris · 100 questions",
                    "Recette automatique réservée au fondateur", "✓",
                    onClick = onBenchmark
                )
            }

            DrawerSectionLabel("INSTANCES")
            listOf(
                Triple("CST", "Organisation et conditions de travail", "▤"),
                Triple("CAP", "Carrière des fonctionnaires", "▦"),
                Triple("CCP", "Agents contractuels", "▧"),
                Triple("F3SCT", "Santé, sécurité et conditions de travail", "✚")
            ).forEach { (code, subtitle, icon) ->
                DrawerLink(
                    title = code,
                    subtitle = subtitle,
                    iconText = icon,
                    selected = selectedInstance == code,
                    onClick = { onInstance(code) }
                )
            }

            DrawerSectionLabel("HISTORIQUE")
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(start = 16.dp)) {
                Text(
                    if (historyLoading) "Chargement…" else "${history.size} discussion(s)",
                    color = JurisVisuals.Muted,
                    fontSize = 12.sp,
                    modifier = Modifier.weight(1f)
                )
                TextButton(onClick = onRefreshHistory) {
                    Text("Actualiser", color = JurisVisuals.Accent, fontSize = 12.sp)
                }
            }
            if (history.isEmpty() && !historyLoading) {
                Text(
                    "Aucune discussion enregistrée dans cet espace.",
                    color = JurisVisuals.Muted,
                    fontSize = 12.sp,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
                )
            }
            history.forEach { conversation ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(modifier = Modifier.weight(1f)) {
                        DrawerLink(
                            title = conversation.title.ifBlank { "Discussion" },
                            subtitle = "${conversation.messageCount} message(s) · ${conversation.publicService}",
                            iconText = "◷",
                            onClick = { onOpenConversation(conversation) }
                        )
                    }
                    IconButton(onClick = { onDeleteConversation(conversation) }) {
                        Text("×", color = JurisVisuals.Muted, fontSize = 22.sp)
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(1.dp)
                    .background(JurisVisuals.Stroke)
            )
            Text(
                "Dikévia · Références juridiques à vérifier",
                modifier = Modifier.padding(start = 16.dp, top = 14.dp),
                color = JurisVisuals.Muted,
                fontSize = 11.sp
            )
        }
    }
}

private fun orbStatusText(state: JurisOrbState): String = when (state) {
    JurisOrbState.LISTENING -> "JURIS vous écoute…"
    JurisOrbState.ANALYZING -> "Analyse de votre demande…"
    JurisOrbState.SEARCHING -> "Recherche documentaire en cours…"
    JurisOrbState.GENERATING -> "Préparation de la réponse…"
    JurisOrbState.COMPLETED -> "Réponse terminée"
    JurisOrbState.ERROR -> "Une difficulté est survenue"
    JurisOrbState.READY -> "Votre assistant juridique territorial"
}

@Composable
private fun WelcomeOrb(modifier: Modifier, state: JurisOrbState, onOpenModules: () -> Unit) {
    BoxWithConstraints(modifier = modifier, contentAlignment = Alignment.Center) {
        val diameter = minOf(200.dp, maxWidth * 0.58f, maxHeight * 0.47f)
            .coerceAtLeast(100.dp)
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center
        ) {
            Box(
                modifier = Modifier
                    .size(diameter + 46.dp)
                    .background(
                        brush = Brush.radialGradient(
                            colors = listOf(
                                JurisVisuals.Accent.copy(alpha = 0.18f),
                                Color(0xFF0A2B55).copy(alpha = 0.16f),
                                Color.Transparent
                            )
                        ),
                        shape = CircleShape
                    ),
                contentAlignment = Alignment.Center
            ) {
                InteractiveJurisOrb(state = state, diameter = diameter, onDoubleTap = onOpenModules)
            }
            Spacer(Modifier.height(10.dp))
            Text(
                "JURIS",
                color = JurisVisuals.Text,
                fontSize = 30.sp,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = 4.sp
            )
            Spacer(Modifier.height(5.dp))
            Text(
                orbStatusText(state),
                color = JurisVisuals.Muted,
                fontSize = 14.sp,
                maxLines = 2
            )
            TextButton(onClick = onOpenModules) {
                Text("Ouvrir les outils syndicaux", color = JurisVisuals.Accent, fontSize = 14.sp,
                    fontWeight = FontWeight.Medium)
            }
            Text("Ou faites un double appui sur la sphère", color = JurisVisuals.Muted,
                fontSize = 11.sp)
        }
    }
}

@Composable
private fun AnswerReferences(message: JurisChatMessage) {
    val entries = remember(message.content, message.sources) {
        jurisReferenceEntries(message.content, message.sources)
    }
    if (entries.isEmpty()) return
    var expanded by remember(message.content, message.sources) { mutableStateOf(false) }
    val cited = entries.filter { it.citedInAnswer }
    val other = entries.filterNot { it.citedInAnswer }
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = JurisVisuals.Panel),
        border = BorderStroke(1.dp, JurisVisuals.Stroke)
    ) {
        Column(Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(onClick = { expanded = !expanded }, modifier = Modifier.fillMaxWidth()) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text("Références juridiques", color = JurisVisuals.Accent, fontWeight = FontWeight.SemiBold)
                        Text("${cited.size} citée(s) · ${other.size} autre(s) source(s)",
                            color = JurisVisuals.Muted, fontSize = 12.sp)
                    }
                    Text(if (expanded) "−" else "+", color = JurisVisuals.Accent, fontSize = 22.sp)
                }
            }
            if (expanded) {
                listOf("Citées dans cette réponse" to cited, "Autres sources à consulter" to other)
                    .forEach { (heading, group) ->
                        if (group.isNotEmpty()) {
                            Text(heading, color = JurisVisuals.Muted, fontSize = 12.sp,
                                fontWeight = FontWeight.SemiBold)
                            group.forEach { entry ->
                                Column(Modifier.fillMaxWidth().padding(vertical = 5.dp),
                                    verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    SelectionContainer {
                                        Text(entry.source.label, color = JurisVisuals.Text,
                                            fontSize = 14.sp, lineHeight = 21.sp)
                                    }
                                    val url = entry.source.url
                                    if (url != null) {
                                        Text(buildAnnotatedString {
                                            withLink(LinkAnnotation.Url(url, TextLinkStyles(style = SpanStyle(
                                                color = JurisVisuals.Accent, textDecoration = TextDecoration.Underline
                                            )))) { append("Ouvrir la source ↗") }
                                        }, fontSize = 14.sp, modifier = Modifier.padding(vertical = 8.dp))
                                    } else {
                                        Text("Lien public non disponible", color = JurisVisuals.Muted, fontSize = 12.sp)
                                    }
                                }
                                Box(Modifier.fillMaxWidth().height(1.dp).background(JurisVisuals.Stroke))
                            }
                        }
                    }
                Text("Une référence citée ne constitue pas à elle seule une validation de son applicabilité.",
                    color = JurisVisuals.Muted, fontSize = 12.sp, modifier = Modifier.padding(bottom = 6.dp))
            }
        }
    }
}

@Composable
private fun MessageCard(
    message: JurisChatMessage,
    speaking: Boolean,
    onCopy: (String) -> Unit,
    onRead: (String) -> Unit,
    onExport: (String) -> Unit,
    onStopReading: () -> Unit
) {
    val fromUser = message.role == "user"
    val display = buildAnnotatedString {
        if (fromUser) {
            append(message.content)
        } else {
            for (part in jurisAnswerParts(message.content, message.sources)) {
                if (part.url == null) {
                    append(part.text)
                } else {
                    val style = SpanStyle(color = JurisVisuals.Accent, textDecoration = TextDecoration.Underline)
                    withLink(LinkAnnotation.Url(part.url, TextLinkStyles(style = style))) { append(part.text) }
                }
            }
        }
    }
    if (fromUser) {
        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterEnd) {
            Column(
                Modifier.fillMaxWidth(0.94f).background(Color(0xFF151C28), RoundedCornerShape(18.dp))
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp)
            ) {
                Text("Vous", color = JurisVisuals.Muted, fontSize = 11.sp, fontWeight = FontWeight.Medium)
                SelectionContainer {
                    Text(display, color = JurisVisuals.Text, fontSize = 15.sp, lineHeight = 23.sp)
                }
            }
        }
    } else {
        // Keep the entire verified answer and its clickable references.
        // No surrounding card: long legal explanations use the available width.
        Column(Modifier.fillMaxWidth().padding(horizontal = 2.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Box(Modifier.size(28.dp).background(JurisVisuals.Raised, CircleShape),
                    contentAlignment = Alignment.Center) {
                    Text("✦", color = JurisVisuals.Accent, fontSize = 18.sp)
                }
                Text("Juris", color = JurisVisuals.Text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            }
            // Presentation only: preserve the original answer for copy, speech and export.
            val readingDisplay = buildAnnotatedString {
                val paragraphLabels = Regex("""(?<=\S)[ \t]+(?=(?:Moyen de défense à examiner|Objection éventuelle)(?:\s|\())""")
                for (part in jurisAnswerParts(message.content, message.sources)) {
                    if (part.url == null) {
                        val readable = part.text.replace(paragraphLabels, "\n\n")
                        if (length > 0 && readable.trimStart().let {
                                it.startsWith("Moyen de défense à examiner") || it.startsWith("Objection éventuelle")
                            } && readable.startsWith(" ")) {
                            append("\n\n")
                            append(readable.trimStart())
                        } else append(readable)
                    } else {
                        val style = SpanStyle(color = JurisVisuals.Accent, fontSize = 13.sp,
                            textDecoration = TextDecoration.Underline)
                        withLink(LinkAnnotation.Url(part.url, TextLinkStyles(style = style))) { append(part.text) }
                    }
                }
            }
            SelectionContainer {
                Text(readingDisplay, color = JurisVisuals.Text, fontSize = 16.sp, lineHeight = 27.sp)
            }
            AnswerReferences(message)
            Box(Modifier.fillMaxWidth().height(1.dp).background(JurisVisuals.Stroke))
            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(2.dp)
            ) {
                TextButton(onClick = { onCopy(display.text) }) { Text("Copier", color = JurisVisuals.Accent, fontSize = 13.sp) }
                TextButton(onClick = { onRead(display.text) }) { Text("Écouter", color = JurisVisuals.Accent, fontSize = 13.sp) }
                TextButton(onClick = { onExport(display.text) }) { Text("Exporter PDF", color = JurisVisuals.Accent, fontSize = 13.sp) }
                if (speaking) TextButton(onClick = onStopReading) { Text("Arrêter", color = JurisVisuals.Accent, fontSize = 13.sp) }
            }
        }
    }
}

@Composable
internal fun PremiumJurisConversation(
    messages: List<JurisChatMessage>,
    state: JurisOrbState,
    sending: Boolean,
    status: String,
    scrollState: ScrollState,
    speaking: Boolean,
    onCopy: (String) -> Unit,
    onRead: (String) -> Unit,
    onExport: (String) -> Unit,
    onStopReading: () -> Unit,
    onOpenModules: () -> Unit,
    modifier: Modifier = Modifier
) {
    if (messages.isEmpty()) {
        WelcomeOrb(modifier, state, onOpenModules)
    } else {
        Column(
            modifier = modifier.verticalScroll(scrollState),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            Spacer(Modifier.height(6.dp))
            messages.forEach { message ->
                MessageCard(message, speaking, onCopy, onRead, onExport, onStopReading)
            }
            if (sending) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    InteractiveJurisOrb(state = state, diameter = 58.dp, onDoubleTap = onOpenModules)
                    Text(
                        status.ifBlank { "JURIS traite votre question…" },
                        color = JurisVisuals.Muted,
                        fontSize = 12.sp
                    )
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}
