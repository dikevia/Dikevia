package fr.dikevia.commercial.feature.home

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import fr.dikevia.commercial.designsystem.InteractiveJurisOrb
import fr.dikevia.commercial.designsystem.JurisOrbState

// The first native workspace exposes only existing actions. Draft shortcuts
// do not create or send requests, and are not standalone dossier or library APIs.
internal enum class WorkspaceAction(val label: String, val symbol: String) {
    DOSSIERS("Dossiers", "◇"),
    INSTANCES("Instances", "▤"),
    DOCUMENTS("Pièces", "▱"),
    DRAFTING("Rédaction", "✎"),
    SOURCES("Bibliothèque", "§"),
    CONTEXT("Contexte", "◎")
}

@Composable
private fun WorkspaceTile(label: String, symbol: String, enabled: Boolean, onClick: () -> Unit, modifier: Modifier) {
    Surface(
        modifier = modifier,
        onClick = onClick,
        enabled = enabled,
        shape = RoundedCornerShape(18.dp),
        color = JurisVisuals.Raised,
        border = BorderStroke(1.dp, JurisVisuals.Stroke)
    ) {
        Column(
            modifier = Modifier.padding(vertical = 7.dp, horizontal = 3.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(symbol, color = if (enabled) JurisVisuals.Accent else JurisVisuals.Muted, fontSize = 21.sp)
            Text(label, color = if (enabled) JurisVisuals.Text else JurisVisuals.Muted,
                fontSize = 12.sp, fontWeight = FontWeight.Medium, textAlign = TextAlign.Center)
        }
    }
}

@Composable
internal fun JurisWorkspaceMenu(
    state: JurisOrbState,
    canWork: Boolean,
    canAttach: Boolean,
    onDismiss: () -> Unit,
    onSelectInstance: (String) -> Unit,
    onSelect: (WorkspaceAction) -> Unit
) {
    val progress = remember { Animatable(0f) }
    LaunchedEffect(Unit) { progress.animateTo(1f, tween(240)) }
    val actions = WorkspaceAction.entries.filter { it != WorkspaceAction.INSTANCES }
    val instanceActions = listOf("CST" to "▤", "CAP" to "▦", "CCP" to "▧", "F3SCT" to "✚")
    fun available(action: WorkspaceAction): Boolean = when (action) {
        WorkspaceAction.CONTEXT -> true
        WorkspaceAction.DOCUMENTS -> canWork && canAttach
        else -> canWork
    }
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(
            modifier = Modifier.widthIn(max = 400.dp).fillMaxWidth().padding(12.dp),
            shape = RoundedCornerShape(28.dp),
            color = JurisVisuals.Background,
            border = BorderStroke(1.dp, JurisVisuals.Stroke)
        ) {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()).padding(12.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Text("ESPACE DE TRAVAIL", color = JurisVisuals.Text, fontSize = 16.sp,
                    fontWeight = FontWeight.SemiBold)
                Text("INSTANCES SYNDICALES", color = JurisVisuals.Muted, fontSize = 12.sp,
                    fontWeight = FontWeight.Medium)
                BoxWithConstraints(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                    if (maxWidth >= 290.dp) {
                        val positions = listOf(-96 to -65, 96 to -65, -96 to 65, 96 to 65)
                        Box(Modifier.width(290.dp).height(222.dp), contentAlignment = Alignment.Center) {
                            Canvas(Modifier.width(220.dp).height(220.dp).alpha(progress.value)) {
                                drawCircle(JurisVisuals.Stroke, radius = 105.dp.toPx(),
                                    style = Stroke(width = 1.dp.toPx()))
                            }
                            InteractiveJurisOrb(state = state, diameter = 92.dp, onDoubleTap = onDismiss)
                            instanceActions.forEachIndexed { index, (code, symbol) ->
                                val (x, y) = positions[index]
                                WorkspaceTile(code, symbol, canWork, { onSelectInstance(code) },
                                    Modifier.offset(x = x.dp * progress.value, y = y.dp * progress.value)
                                        .width(94.dp).alpha(progress.value))
                            }
                        }
                    } else {
                        // Compact screen: keep every direct instance reachable without a second picker.
                        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            instanceActions.chunked(2).forEach { pair ->
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    pair.forEach { (code, symbol) ->
                                        WorkspaceTile(code, symbol, canWork, { onSelectInstance(code) },
                                            Modifier.weight(1f))
                                    }
                                }
                            }
                        }
                    }
                }
                Text("AUTRES OUTILS", color = JurisVisuals.Muted, fontSize = 12.sp,
                    fontWeight = FontWeight.Medium)
                actions.chunked(2).forEach { pair ->
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        pair.forEach { action ->
                            WorkspaceTile(action.label, action.symbol, available(action), { onSelect(action) },
                                Modifier.weight(1f))
                        }
                        if (pair.size == 1) {
                            Box(Modifier.weight(1f))
                        }
                    }
                }
                Text("Choisissez une instance pour préparer son travail juridique, ou ouvrez un autre outil.",
                    color = JurisVisuals.Muted, textAlign = TextAlign.Center, fontSize = 12.sp)
                TextButton(onClick = onDismiss) { Text("Fermer", color = JurisVisuals.Accent) }
            }
        }
    }
}
