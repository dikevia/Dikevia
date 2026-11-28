package fr.dikevia.commercial.designsystem

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * Native JURIS orb, rendered procedurally in Compose.
 *
 * The sphere is built from layered radial lighting, a shaded glass shell,
 * internal refraction bands and state-driven fluid distortions. Activity
 * effects are driven only by the state supplied by the host.
 */
enum class JurisOrbState(
    val accessibilityLabel: String,
    val pulseDurationMs: Int
) {
    READY("Assistant prêt", 6200),
    LISTENING("Entrée vocale active", 2300),
    ANALYZING("Analyse en cours", 1750),
    SEARCHING("Recherche documentaire en cours", 2050),
    GENERATING("Réponse en cours de génération", 1350),
    COMPLETED("Réponse terminée", 5000),
    ERROR("Assistant indisponible ou en erreur", 3000)
}

private fun Float.rad(): Float = this * PI.toFloat() / 180f

@Composable
fun JurisOrb(
    state: JurisOrbState,
    modifier: Modifier = Modifier,
    diameter: Dp = 160.dp,
    tilt: Offset = Offset.Zero
) {
    val transition = rememberInfiniteTransition(label = "juris-glass-orb")
    val active = state == JurisOrbState.ANALYZING || state == JurisOrbState.SEARCHING || state == JurisOrbState.GENERATING
    val thinking = state == JurisOrbState.ANALYZING || state == JurisOrbState.SEARCHING
    val listening = state == JurisOrbState.LISTENING
    val searching = state == JurisOrbState.SEARCHING
    val generating = state == JurisOrbState.GENERATING
    val error = state == JurisOrbState.ERROR

    // Blend state changes instead of snapping the glass lighting to a new profile.
    val activityTarget = when (state) {
        JurisOrbState.READY -> 0.08f
        JurisOrbState.LISTENING -> 0.38f
        JurisOrbState.ANALYZING -> 0.72f
        JurisOrbState.SEARCHING -> 0.86f
        JurisOrbState.GENERATING -> 1f
        JurisOrbState.COMPLETED -> 0.24f
        JurisOrbState.ERROR -> 0.12f
    }
    val activityLevel by animateFloatAsState(
        targetValue = activityTarget,
        animationSpec = tween(durationMillis = 900, easing = FastOutSlowInEasing),
        label = "orb-state-crossfade"
    )
    val focusLevel by animateFloatAsState(
        targetValue = if (generating) 1f else if (searching) 0.62f else 0f,
        animationSpec = tween(durationMillis = 1100, easing = FastOutSlowInEasing),
        label = "orb-core-focus"
    )

    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = 2f * PI.toFloat(),
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (state) {
                    JurisOrbState.ANALYZING -> 4200
                    JurisOrbState.SEARCHING -> 5200
                    JurisOrbState.GENERATING -> 3300
                    JurisOrbState.LISTENING -> 7000
                    else -> 18000
                },
                easing = LinearEasing
            ),
            repeatMode = RepeatMode.Restart
        ),
        label = "internal-fluid-motion"
    )
    val breathing by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(state.pulseDurationMs, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "glass-breathing"
    )
    val distortion by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = if (thinking) 1150 else 2100,
                easing = FastOutSlowInEasing
            ),
            repeatMode = RepeatMode.Reverse
        ),
        label = "thinking-distortion"
    )

    Box(
        modifier = modifier
            .size(diameter)
            .semantics {
                contentDescription = state.accessibilityLabel
                role = Role.Image
            },
        contentAlignment = Alignment.Center
    ) {
        Canvas(Modifier.size(diameter)) {
            val w = size.width
            val h = size.height
            val unit = size.minDimension
            val c = center
            val radius = unit * (0.365f + breathing * if (active) 0.012f else 0.004f)
            val motion = phase
            val bend = activityLevel
            val warp = distortion * bend
            val coreRadiusFactor = 0.66f - focusLevel * 0.17f
            val yaw = tilt.x.coerceIn(-1f, 1f) * 0.13f
            val pitch = tilt.y.coerceIn(-1f, 1f) * 0.10f
            val blue = if (error) Color(0xFF91A4B5) else Color(0xFF3988B8)
            val emerald = if (error) Color(0xFF718B8B) else Color(0xFF42B99B)

            // Ambient light around the object: deliberately soft, not a neon ring.
            drawCircle(
                brush = Brush.radialGradient(
                    0f to blue.copy(alpha = 0.16f + activityLevel * 0.18f),
                    0.48f to Color(0xFF174B70).copy(alpha = 0.16f),
                    1f to Color.Transparent,
                    center = c,
                    radius = unit * 0.53f
                ),
                radius = unit * (0.53f + if (listening) 0.035f else 0f),
                center = c
            )

            // Subtle cast shadow gives the glass body separation from the background.
            drawCircle(
                color = Color(0xFF020B17).copy(alpha = 0.24f),
                radius = radius * 0.99f,
                center = c + Offset(unit * 0.018f, unit * 0.045f)
            )

            // Deep body with a dark rim and a cool, volumetric centre.
            drawCircle(
                brush = Brush.radialGradient(
                    0f to Color(0xFF1D5A7E),
                    0.30f to Color(0xFF123D60),
                    0.67f to Color(0xFF09243D),
                    0.91f to Color(0xFF06182C),
                    1f to Color(0xFF020D1B),
                    center = c + Offset(-radius * 0.12f, -radius * 0.17f),
                    radius = radius * 1.48f
                ),
                radius = radius,
                center = c
            )

            // Keep every internal refraction and current physically contained by the glass volume.
            val glassClip = Path().apply {
                addOval(androidx.compose.ui.geometry.Rect(c.x - radius, c.y - radius, c.x + radius, c.y + radius))
            }
            clipPath(glassClip) {
            // Inner translucent strata. Their offset and curvature change with the
            // host state, creating the impression of depth inside a solid glass body.
            repeat(4) { layer ->
                val t = layer.toFloat()
                val layerRadius = radius * (0.76f - t * 0.105f)
                val driftX = sin(motion * (0.65f + t * 0.17f) + t) * radius * (0.045f + warp * 0.025f) + yaw * radius * (0.12f - t * 0.012f)
                val driftY = cos(motion * (0.52f + t * 0.13f) + t * 1.7f) * radius * (0.035f + warp * 0.035f) + pitch * radius * (0.10f - t * 0.01f)
                drawCircle(
                    brush = Brush.radialGradient(
                        0f to Color(0xFF83D5F2).copy(alpha = 0.10f + warp * 0.035f),
                        0.48f to Color(0xFF287EAA).copy(alpha = 0.10f),
                        1f to Color.Transparent,
                        center = c + Offset(driftX - radius * 0.12f, driftY - radius * 0.16f),
                        radius = layerRadius
                    ),
                    radius = layerRadius,
                    center = c + Offset(driftX, driftY)
                )
            }

            // Listening is represented by two restrained pressure waves inside the glass.
            // Their expansion follows the breathing cycle; no external neon rings are added.
            if (listening) {
                val waveAlpha = 0.10f + breathing * 0.10f
                drawCircle(
                    color = Color(0xFFBDEEFF).copy(alpha = waveAlpha),
                    radius = radius * (0.24f + breathing * 0.19f),
                    center = c,
                    style = Stroke(width = unit * 0.008f)
                )
                drawCircle(
                    color = Color(0xFF75CDEB).copy(alpha = waveAlpha * 0.62f),
                    radius = radius * (0.48f + breathing * 0.13f),
                    center = c,
                    style = Stroke(width = unit * 0.005f)
                )
            }

            // A fluid luminous current bends through the inner volume while JURIS thinks.
            repeat(if (active) 5 else 3) { index ->
                val idx = index.toFloat()
                val path = Path()
                val baseY = c.y + (idx - 2f) * radius * 0.19f
                val startX = c.x - radius * 0.76f
                val endX = c.x + radius * 0.76f
                val amplitude = radius * (0.025f + warp * 0.11f)
                val wave = motion * (0.7f + idx * 0.12f) + idx * 1.35f
                path.moveTo(startX, baseY + sin(wave) * amplitude)
                path.cubicTo(
                    c.x - radius * 0.42f,
                    baseY - amplitude * (1.3f + sin(wave)),
                    c.x + radius * 0.32f,
                    baseY + amplitude * (1.1f + cos(wave)),
                    endX,
                    baseY + sin(wave + 1.8f) * amplitude
                )
                drawPath(
                    path = path,
                    brush = Brush.horizontalGradient(
                        listOf(
                            Color.Transparent,
                            if (index % 2 == 0) blue.copy(alpha = 0.13f + warp * 0.13f)
                            else emerald.copy(alpha = 0.10f + warp * 0.12f),
                            Color(0xFFB7EFFF).copy(alpha = 0.13f + warp * 0.12f),
                            Color.Transparent
                        ),
                        startX = startX,
                        endX = endX
                    ),
                    style = Stroke(width = unit * (0.012f + warp * 0.008f), cap = StrokeCap.Round)
                )
            }

            // Concentrated core light shifts and intensifies during analysis/generation.
            val coreOffset = Offset(
                sin(motion * 0.8f) * radius * (0.08f + warp * 0.04f),
                cos(motion * 0.63f) * radius * (0.06f + warp * 0.05f)
            )
            drawCircle(
                brush = Brush.radialGradient(
                    0f to Color(0xFFD8F7FF).copy(alpha = 0.48f + activityLevel * 0.38f),
                    0.22f to Color(0xFF76CFF0).copy(alpha = 0.45f + focusLevel * 0.18f),
                    0.58f to Color(0xFF2586B5).copy(alpha = 0.18f),
                    1f to Color.Transparent,
                    center = c + coreOffset,
                    radius = radius * (coreRadiusFactor + breathing * (0.035f + activityLevel * 0.07f))
                ),
                radius = radius * coreRadiusFactor,
                center = c + coreOffset
            )

            // Thin curved caustics add glass-like internal reflections.
            repeat(3) { index ->
                val angularSpeed = when {
                    searching -> 0.27f
                    generating -> 0.10f
                    thinking -> 0.17f
                    else -> 0.055f
                }
                val angle = motion * angularSpeed + index * 2.1f
                rotate(angle * 57.2958f, pivot = c) {
                    drawArc(
                        brush = Brush.sweepGradient(
                            listOf(
                                Color.Transparent,
                                Color(0xFFBDEEFF).copy(alpha = 0.34f - index * 0.06f),
                                emerald.copy(alpha = 0.15f),
                                Color.Transparent
                            ),
                            center = c
                        ),
                        startAngle = 205f + index * 28f,
                        sweepAngle = 105f,
                        useCenter = false,
                        topLeft = Offset(c.x - radius * (0.72f - index * 0.10f), c.y - radius * 0.54f),
                        size = androidx.compose.ui.geometry.Size(
                            radius * (1.44f - index * 0.20f),
                            radius * (1.08f - index * 0.14f)
                        ),
                        style = Stroke(width = unit * (0.009f - index * 0.0015f), cap = StrokeCap.Round)
                    )
                }
            }

            }

            // Outer shell: transparent-looking edge, bright grazing highlight and a
            // restrained lower emerald reflection.
            drawCircle(
                brush = Brush.radialGradient(
                    0f to Color.Transparent,
                    0.72f to Color.Transparent,
                    0.88f to Color(0xFF8FD9F3).copy(alpha = 0.07f),
                    0.94f to Color(0xFFBFEFFF).copy(alpha = 0.20f),
                    0.985f to Color(0xFF6EB9D5).copy(alpha = 0.32f),
                    1f to Color(0xFF061426).copy(alpha = 0.86f),
                    center = c - Offset(radius * (0.18f + yaw * 0.08f), radius * (0.23f + pitch * 0.08f)),
                    radius = radius * 1.23f
                ),
                radius = radius,
                center = c
            )
            drawCircle(
                color = Color(0xFFA8E7FA).copy(alpha = 0.28f),
                radius = radius * 0.985f,
                center = c,
                style = Stroke(width = unit * 0.006f)
            )

            // Specular reflection from an upper-left softbox.
            drawOval(
                brush = Brush.radialGradient(
                    0f to Color.White.copy(alpha = 0.48f),
                    0.35f to Color(0xFFD9F5FF).copy(alpha = 0.16f),
                    1f to Color.Transparent,
                    center = c - Offset(radius * (0.43f + yaw * 0.16f), radius * (0.56f + pitch * 0.16f)),
                    radius = radius * 0.52f
                ),
                topLeft = c - Offset(radius * (0.79f + yaw * 0.16f), radius * (0.91f + pitch * 0.16f)),
                size = androidx.compose.ui.geometry.Size(radius * 0.72f, radius * 0.43f)
            )
            drawArc(
                color = Color(0xFFD8F5FF).copy(alpha = 0.50f),
                startAngle = 202f + yaw * 30f,
                sweepAngle = 42f,
                useCenter = false,
                topLeft = c - Offset(radius * 0.84f, radius * 0.91f),
                size = androidx.compose.ui.geometry.Size(radius * 1.28f, radius * 1.35f),
                style = Stroke(width = unit * 0.012f, cap = StrokeCap.Round)
            )
            // A narrow, low-energy grazing reflection gives the right flank a second
            // optical highlight without creating another decorative ring.
            drawArc(
                color = Color(0xFFC9F0FF).copy(alpha = 0.13f),
                startAngle = 318f + yaw * 22f,
                sweepAngle = 24f,
                useCenter = false,
                topLeft = c - Offset(radius * 0.91f, radius * 0.91f),
                size = androidx.compose.ui.geometry.Size(radius * 1.82f, radius * 1.82f),
                style = Stroke(width = unit * 0.008f, cap = StrokeCap.Round)
            )

            // A faint emerald bounce light is visible only on the lower-right glass edge.
            drawArc(
                color = emerald.copy(alpha = if (active) 0.42f else 0.20f),
                startAngle = 28f + pitch * 35f,
                sweepAngle = 54f,
                useCenter = false,
                topLeft = c - Offset(radius * 0.96f, radius * 0.96f),
                size = androidx.compose.ui.geometry.Size(radius * 1.92f, radius * 1.92f),
                style = Stroke(width = unit * 0.018f, cap = StrokeCap.Round)
            )
        }
    }
}

/** Drag gently to change the apparent viewing angle of the glass body. */
@Composable
fun InteractiveJurisOrb(
    state: JurisOrbState,
    modifier: Modifier = Modifier,
    diameter: Dp = 160.dp
) {
    var tilt by remember { mutableStateOf(Offset.Zero) }

    JurisOrb(
        state = state,
        diameter = diameter,
        tilt = tilt,
        modifier = modifier.pointerInput(Unit) {
            detectDragGestures(
                onDragEnd = { tilt = Offset.Zero },
                onDragCancel = { tilt = Offset.Zero }
            ) { _, dragAmount ->
                tilt = Offset(
                    (tilt.x + dragAmount.x / 300f).coerceIn(-1f, 1f),
                    (tilt.y + dragAmount.y / 300f).coerceIn(-1f, 1f)
                )
            }
        }
    )
}
