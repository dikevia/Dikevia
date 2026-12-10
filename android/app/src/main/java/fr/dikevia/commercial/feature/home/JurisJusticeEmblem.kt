package fr.dikevia.commercial.feature.home

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.State
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.dp
import kotlin.math.cos
import kotlin.math.sin

/** Decorative emblem: the oscillation does not represent a legal verdict. */
@Composable
internal fun JurisJusticeEmblem(animated: Boolean, modifier: Modifier = Modifier) {
    val tilt: State<Float>? = if (animated) {
        rememberInfiniteTransition(label = "justice-balance").animateFloat(
            initialValue = -9f,
            targetValue = 9f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 1800, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse
            ),
            label = "beam-tilt"
        )
    } else null

    Canvas(modifier.size(30.dp).background(JurisVisuals.Raised, CircleShape)) {
        // The pillar remains upright, only the beam and suspended pans move.
        val unit = size.minDimension / 32f
        val ink = JurisVisuals.Accent
        val pivot = Offset(16f * unit, 10.5f * unit)
        val radians = ((tilt?.value ?: 0f) * Math.PI / 180.0).toFloat()
        val arm = Offset(cos(radians) * 10f * unit, sin(radians) * 10f * unit)
        val stroke = 1.45f * unit

        fun line(start: Offset, end: Offset, width: Float = stroke) {
            drawLine(ink, start, end, strokeWidth = width, cap = StrokeCap.Round)
        }
        fun point(x: Float, y: Float) = Offset(x * unit, y * unit)

        line(point(16f, 6f), point(16f, 25f))
        line(point(10.5f, 26f), point(21.5f, 26f), 1.8f * unit)
        line(point(13f, 23.8f), point(19f, 23.8f))
        val left = pivot - arm
        val right = pivot + arm
        line(left, right, 1.8f * unit)
        for (hook in listOf(left, right)) {
            val leftLip = hook + Offset(-3.8f * unit, 8.0f * unit)
            val rightLip = hook + Offset(3.8f * unit, 8.0f * unit)
            line(hook, leftLip, 1.05f * unit)
            line(hook, rightLip, 1.05f * unit)
            val pan = Path().apply {
                moveTo(leftLip.x, leftLip.y)
                lineTo(rightLip.x, rightLip.y)
                quadraticBezierTo(
                    hook.x, hook.y + 13.5f * unit,
                    leftLip.x, leftLip.y
                )
                close()
            }
            drawPath(pan, ink.copy(alpha = 0.13f))
            drawPath(pan, ink, style = Stroke(width = 1.25f * unit, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
        drawCircle(JurisVisuals.Raised, radius = 2.0f * unit, center = pivot)
        drawCircle(ink, radius = 1.25f * unit, center = pivot)
        drawCircle(ink, radius = 1.35f * unit, center = point(16f, 5.3f))
    }
}
