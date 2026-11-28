package fr.dikevia.commercial.designsystem

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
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
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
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
 * JURIS visual identity: glacier, steel and midnight blue.
 * Electric filaments are shown only while the host reports real analysis
 * or generation activity. The component does not infer backend activity.
 */
enum class JurisOrbState(
    val accessibilityLabel: String,
    val pulseDurationMs: Int
) {
    READY("Assistant prêt", 3800),
    LISTENING("Entrée vocale active", 1500),
    ANALYZING("Analyse en cours", 1700),
    GENERATING("Réponse en cours de génération", 1150),
    COMPLETED("Réponse terminée", 3800),
    ERROR("Assistant indisponible ou en erreur", 2600)
}

private data class V3(val x: Float, val y: Float, val z: Float)

/**
 * Ring orientation and motion are integer multiples of the main 360° cycle,
 * so their animation loops close without a visible angular discontinuity.
 */
private data class RingSpec(
    val radius: Float,
    val tiltXDeg: Float,
    val tiltZDeg: Float,
    val precession: Int,
    val spin: Int,
    val nodes: Int,
    val alpha: Float
)

private val RING_SPECS = listOf(
    RingSpec(0.340f, 68f, 10f, 1, 1, 2, 0.80f),
    RingSpec(0.395f, 52f, -38f, -1, -2, 1, 0.55f),
    RingSpec(0.440f, 78f, 62f, 2, 1, 2, 0.38f)
)

private fun Float.rad(): Float = this * PI.toFloat() / 180f

private fun ringPoint(
    radius: Float,
    angle: Float,
    tiltX: Float,
    tiltZ: Float,
    yaw: Float,
    globalYaw: Float,
    globalPitch: Float
): V3 {
    val x0 = radius * cos(angle)
    val y0 = radius * sin(angle)

    // Rotate around X, then Z.
    val y1 = y0 * cos(tiltX)
    val z1 = y0 * sin(tiltX)
    val x2 = x0 * cos(tiltZ) - y1 * sin(tiltZ)
    val y2 = x0 * sin(tiltZ) + y1 * cos(tiltZ)

    // Ring precession around Y, combined with user-controlled yaw.
    val combinedYaw = yaw + globalYaw
    val x3 = x2 * cos(combinedYaw) + z1 * sin(combinedYaw)
    val z3 = -x2 * sin(combinedYaw) + z1 * cos(combinedYaw)

    // Global pitch.
    val y4 = y2 * cos(globalPitch) - z3 * sin(globalPitch)
    val z4 = y2 * sin(globalPitch) + z3 * cos(globalPitch)
    return V3(x3, y4, z4)
}

/**
 * tilt is normalized to -1..1 on each axis. It can be driven by touch or,
 * later, by a device gyroscope without changing the renderer.
 */
@Composable
fun JurisOrb(
    state: JurisOrbState,
    modifier: Modifier = Modifier,
    diameter: Dp = 160.dp,
    tilt: Offset = Offset.Zero
) {
    val transition = rememberInfiniteTransition(label = "juris-orb")
    val active = state == JurisOrbState.ANALYZING || state == JurisOrbState.GENERATING

    val pulse by transition.animateFloat(
        initialValue = 0.965f,
        targetValue = if (active) 1.075f else 1.025f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = state.pulseDurationMs,
                easing = FastOutSlowInEasing
            ),
            repeatMode = RepeatMode.Reverse
        ),
        label = "juris-core-pulse"
    )

    val orbit by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (state) {
                    JurisOrbState.ANALYZING -> 6200
                    JurisOrbState.GENERATING -> 4200
                    else -> 26000
                },
                easing = LinearEasing
            ),
            repeatMode = RepeatMode.Restart
        ),
        label = "juris-orbit"
    )

    val charge by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = if (state == JurisOrbState.GENERATING) 900 else 1450,
                easing = LinearEasing
            ),
            repeatMode = RepeatMode.Restart
        ),
        label = "juris-electric-charge"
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
            val centerPoint = center
            val unit = size.minDimension
            val coreRadius = unit * 0.285f * pulse
            val focalLength = unit * 4f
            val globalYaw = tilt.x.coerceIn(-1f, 1f) * 0.6f
            val globalPitch = tilt.y.coerceIn(-1f, 1f) * 0.45f

            val activeColor =
                if (state == JurisOrbState.ERROR) Color(0xFF8A9AAA)
                else Color(0xFF54B5ED)
            val electricColor =
                if (state == JurisOrbState.GENERATING) Color(0xFFBDEBFF)
                else Color(0xFF68B4DF)

            fun project(point: V3): Offset {
                val perspective = focalLength / (focalLength - point.z)
                return Offset(
                    centerPoint.x + point.x * perspective,
                    centerPoint.y + point.y * perspective
                )
            }

            // Draw the rear or front half of each ring according to depth.
            fun drawRings(front: Boolean) {
                val segments = 96
                RING_SPECS.forEachIndexed { ringIndex, spec ->
                    val tiltX = spec.tiltXDeg.rad()
                    val tiltZ = spec.tiltZDeg.rad()
                    val yaw = (orbit * spec.precession).rad()
                    val radius = unit * spec.radius

                    var previous = ringPoint(
                        radius, 0f, tiltX, tiltZ, yaw, globalYaw, globalPitch
                    )

                    for (index in 1..segments) {
                        val angle = 2f * PI.toFloat() * index / segments
                        val point = ringPoint(
                            radius, angle, tiltX, tiltZ, yaw, globalYaw, globalPitch
                        )
                        val meanDepth = (previous.z + point.z) / 2f

                        if ((meanDepth >= 0f) == front) {
                            val normalizedDepth = (meanDepth / radius).coerceIn(-1f, 1f)
                            val alpha = (
                                spec.alpha * (0.55f + 0.45f * normalizedDepth)
                            ).coerceIn(0.05f, 1f)

                            drawLine(
                                color = activeColor.copy(alpha = alpha),
                                start = project(previous),
                                end = project(point),
                                strokeWidth = (if (front) 1.4.dp else 0.9.dp).toPx(),
                                cap = StrokeCap.Round
                            )
                        }
                        previous = point
                    }

                    repeat(spec.nodes) { nodeIndex ->
                        val angle = (orbit * spec.spin).rad() +
                            nodeIndex * 2f * PI.toFloat() / spec.nodes
                        val point = ringPoint(
                            radius, angle, tiltX, tiltZ, yaw, globalYaw, globalPitch
                        )

                        if ((point.z >= 0f) == front) {
                            val perspective = focalLength / (focalLength - point.z)
                            val depth = (
                                0.65f + 0.35f * (point.z / radius)
                            ).coerceIn(0.4f, 1f)
                            val position = project(point)

                            drawCircle(
                                color = activeColor.copy(alpha = 0.28f * depth),
                                radius = (if (active) 7.dp else 5.dp).toPx() * perspective,
                                center = position
                            )
                            drawCircle(
                                color = (if (ringIndex == 0) Color.White else activeColor)
                                    .copy(alpha = depth),
                                radius = (if (active) 2.8.dp else 2.dp).toPx() * perspective,
                                center = position
                            )
                        }
                    }
                }
            }

            // Atmospheric halo.
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        Color(0x6654B5ED).copy(alpha = if (active) 0.52f else 0.28f),
                        Color(0x33287FBD).copy(alpha = if (active) 0.42f else 0.20f),
                        Color.Transparent
                    ),
                    center = centerPoint,
                    radius = unit * if (active) 0.50f else 0.47f
                ),
                radius = unit * 0.49f,
                center = centerPoint
            )

            // Rear ring segments are painted first and hidden by the sphere.
            drawRings(front = false)

            // Electrical filaments appear only during real analysis/generation.
            if (active) {
                val arcCount = if (state == JurisOrbState.GENERATING) 4 else 3
                repeat(arcCount) { arcIndex ->
                    val baseAngle = charge * 360f +
                        arcIndex * (360f / arcCount) + orbit * 0.22f
                    val path = Path()
                    val segments = 9
                    val startRadius = unit * 0.325f

                    for (step in 0..segments) {
                        val angle = (baseAngle + step * 4.2f).rad()
                        val jitter = when (step % 3) {
                            0 -> -unit * 0.012f
                            1 -> unit * 0.018f
                            else -> 0f
                        }
                        val radius = startRadius + jitter
                        val point = Offset(
                            centerPoint.x + cos(angle) * radius,
                            centerPoint.y + sin(angle) * radius
                        )
                        if (step == 0) path.moveTo(point.x, point.y)
                        else path.lineTo(point.x, point.y)
                    }

                    drawPath(
                        path = path,
                        color = electricColor.copy(alpha = 0.22f),
                        style = Stroke(
                            width = 6.dp.toPx(),
                            cap = StrokeCap.Round,
                            join = StrokeJoin.Round
                        )
                    )
                    drawPath(
                        path = path,
                        color = electricColor.copy(alpha = 0.92f),
                        style = Stroke(
                            width = 1.45.dp.toPx(),
                            cap = StrokeCap.Round,
                            join = StrokeJoin.Round
                        )
                    )

                    val endAngle = (baseAngle + segments * 4.2f).rad()
                    drawCircle(
                        color = Color.White.copy(alpha = 0.9f),
                        radius = 2.dp.toPx(),
                        center = Offset(
                            centerPoint.x + cos(endAngle) * startRadius,
                            centerPoint.y + sin(endAngle) * startRadius
                        )
                    )
                }
            }

            // Volumetric glass-like outer core.
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        Color(0xFFBDEBFF),
                        Color(0xFF287FBD),
                        Color(0xFF17283B)
                    ),
                    center = centerPoint,
                    radius = coreRadius * 1.22f
                ),
                radius = coreRadius * 1.08f,
                center = centerPoint
            )

            // Main luminous body.
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        Color.White,
                        Color(0xFFEAF7FF),
                        Color(0xFF8BD2F5),
                        Color(0xFF287FBD),
                        Color(0xFF17283B)
                    ),
                    center = centerPoint - Offset(
                        coreRadius * 0.34f,
                        coreRadius * 0.38f
                    ),
                    radius = coreRadius * 1.52f
                ),
                radius = coreRadius,
                center = centerPoint
            )

            // Bounce light from below adds volume.
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        Color(0xFF8BD2F5).copy(alpha = 0.38f),
                        Color.Transparent
                    ),
                    center = centerPoint + Offset(
                        coreRadius * 0.38f,
                        coreRadius * 0.62f
                    ),
                    radius = coreRadius * 0.7f
                ),
                radius = coreRadius,
                center = centerPoint
            )

            // Specular highlight and inner glass contour.
            drawCircle(
                color = Color.White.copy(alpha = 0.72f),
                radius = coreRadius * 0.16f,
                center = centerPoint - Offset(
                    coreRadius * 0.31f,
                    coreRadius * 0.34f
                )
            )
            drawCircle(
                color = Color(0xFFBDEBFF).copy(
                    alpha = if (active) 0.78f else 0.42f
                ),
                radius = coreRadius * 0.76f,
                center = centerPoint,
                style = Stroke(width = 0.85.dp.toPx())
            )

            // Front ring segments pass over the core.
            drawRings(front = true)
        }
    }
}

/**
 * Native touch interaction: drag to change the orb's viewing angle.
 * The tilt resets when the gesture ends.
 */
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
