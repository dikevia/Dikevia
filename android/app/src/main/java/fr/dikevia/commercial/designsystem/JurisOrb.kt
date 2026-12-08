package fr.dikevia.commercial.designsystem

import android.graphics.RuntimeShader
import android.os.Build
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
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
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
import kotlinx.coroutines.launch

/**
 * JURIS glass orb.
 *
 * Android 13+ uses a compact AGSL fragment shader for a ray-marched-looking
 * refractive sphere and animated plasma. Older Android versions use a
 * lightweight Compose gradient fallback. The public state/API is retained
 * for compatibility with the native home screen.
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

private val ORB_AGSL = """
uniform float2 resolution;
uniform float time;
uniform float energy;
uniform float pulse;
uniform float2 touch;
uniform float3 tint;

float hash31(float3 p) {
    p = fract(p * 0.3183099 + 0.1);
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}
float noise3(float3 p) {
    float3 i = floor(p);
    float3 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(hash31(i), hash31(i + float3(1.0,0.0,0.0)), f.x);
    float b = mix(hash31(i + float3(0.0,1.0,0.0)), hash31(i + float3(1.0,1.0,0.0)), f.x);
    float c = mix(hash31(i + float3(0.0,0.0,1.0)), hash31(i + float3(1.0,0.0,1.0)), f.x);
    float d = mix(hash31(i + float3(0.0,1.0,1.0)), hash31(i + float3(1.0,1.0,1.0)), f.x);
    return mix(mix(a,b,f.y), mix(c,d,f.y), f.z);
}
float fbm(float3 p) {
    float value = 0.0;
    float amplitude = 0.5;
    for (int i = 0; i < 4; i++) {
        value += amplitude * noise3(p);
        p = p * 2.02 + float3(1.7,9.2,3.1);
        amplitude *= 0.5;
    }
    return value;
}

half4 main(float2 fragCoord) {
    float2 uv = (fragCoord - 0.5 * resolution) / min(resolution.x, resolution.y);
    uv.y = -uv.y;
    const float sphereRadius = 0.385;
    float radial = length(uv) / sphereRadius;
    float edge = 1.0 - smoothstep(0.982, 1.018, radial);
    float speed = 0.55 + energy * 2.15;
    float halo = exp(-max(radial - 0.91, 0.0) * 7.0) * (0.10 + 0.27 * energy);
    float pulseWave = exp(-pow((radial - (0.92 + pulse * 0.52)) * 18.0, 2.0)) * (1.0 - pulse) * 0.28;
    float3 color = float3(0.0);

    if (radial < 1.035) {
        float z = sqrt(max(1.0 - min(radial * radial, 1.0), 0.0));
        float3 normal = normalize(float3(uv / sphereRadius, max(z, 0.001)));
        float3 viewDir = float3(0.0, 0.0, 1.0);
        float3 refracted = refract(-viewDir, normal, 1.0 / 1.46);
        float fresnel = pow(1.0 - max(dot(normal, viewDir), 0.0), 4.0);

        // A slowly deforming plasma volume, displaced by the user's drag.
        float2 q = normal.xy + refracted.xy * 0.72 + touch * 0.20;
        float3 field = float3(q * 2.25, time * 0.20 * speed);
        float turbulence = fbm(field * 1.65 + float3(0.0, 0.0, fbm(field * 2.4) * 1.4));
        float core = exp(-dot(q, q) * 2.9);
        float filament = smoothstep(0.48, 0.86, turbulence + 0.18 * sin(q.x * 8.0 + time * speed));

        float3 deepBlue = float3(0.008, 0.035, 0.095);
        float3 oceanBlue = float3(0.025, 0.24, 0.48);
        float3 iceBlue = float3(0.40, 0.78, 0.98);
        color = mix(deepBlue, oceanBlue, clamp(turbulence * 1.25 + core * 0.38, 0.0, 1.0));
        color += iceBlue * filament * (0.10 + energy * 0.16);
        float heartbeat = 0.88 + 0.12 * sin(time * (1.7 + energy * 4.0));
        color += float3(0.55, 0.88, 1.0) * pow(core, 2.0) * (0.38 + energy * 0.78) * heartbeat;

        // Refractive glass rim and grazing reflections.
        color += float3(0.25, 0.72, 1.0) * fresnel * (0.48 + energy * 0.38);
        float3 lightDir = normalize(float3(-0.48 + touch.x * 0.22, 0.62 + touch.y * 0.22, 0.72));
        float3 reflected = reflect(-viewDir, normal);
        float specular = pow(max(dot(reflected, lightDir), 0.0), 52.0);
        color += float3(0.82, 0.94, 1.0) * specular * 1.35;
        color += float3(0.12, 0.55, 0.46) * pow(max(dot(normal, normalize(float3(0.45,-0.65,0.62))), 0.0), 9.0) * 0.17;
        color += float3(0.34, 0.67, 0.92) * pow(z, 0.65) * smoothstep(-0.35, 0.75, -normal.y) * 0.12;

        // Soft internal caustic streaks.
        float caustic = pow(max(0.0, sin((q.x * 5.2 + q.y * 3.1) + time * speed * 0.42 + turbulence * 4.0)), 12.0);
        color += float3(0.30, 0.76, 0.90) * caustic * (0.08 + energy * 0.12);
        color *= 0.86 + 0.14 * smoothstep(-0.8, 0.7, normal.y);
    }

    // Preserve the original plasma field; grade only the optical output.
    color *= tint;
    color += color * (1.0 - clamp(color, 0.0, 1.0)) * 0.12;
    float3 haloColor = float3(0.12, 0.48, 0.78) * tint;
    float alpha = clamp(edge + (halo + pulseWave) * (1.0 - edge), 0.0, 1.0);
    float3 outputColor = color * edge + haloColor * (halo + pulseWave) * (1.0 - edge);
    return half4(outputColor, alpha);
}
"""

private fun energyFor(state: JurisOrbState): Float = when (state) {
    JurisOrbState.READY -> 0.14f
    JurisOrbState.LISTENING -> 0.58f
    JurisOrbState.ANALYZING -> 0.78f
    JurisOrbState.SEARCHING -> 0.92f
    JurisOrbState.GENERATING -> 1.0f
    JurisOrbState.COMPLETED -> 0.30f
    JurisOrbState.ERROR -> 0.12f
}

@Composable
fun JurisOrb(
    state: JurisOrbState,
    modifier: Modifier = Modifier,
    diameter: Dp = 160.dp,
    tilt: Offset = Offset.Zero,
    pulse: Float = 1f
) {
    val energy by animateFloatAsState(
        targetValue = energyFor(state),
        animationSpec = tween(850, easing = FastOutSlowInEasing),
        label = "juris-orb-energy"
    )
    val tintTarget = when (state) {
        JurisOrbState.READY -> Color(0.82f, 0.94f, 1f)
        JurisOrbState.LISTENING -> Color(0.75f, 1f, 0.95f)
        JurisOrbState.SEARCHING -> Color(0.68f, 0.95f, 1f)
        JurisOrbState.ANALYZING -> Color(1f, 0.68f, 1f)
        JurisOrbState.GENERATING -> Color(0.94f, 0.82f, 1f)
        JurisOrbState.COMPLETED -> Color(0.76f, 1f, 0.95f)
        JurisOrbState.ERROR -> Color(1f, 0.72f, 0.72f)
    }
    val tintR by animateFloatAsState(tintTarget.red, tween(1100), label = "orb-tint-r")
    val tintG by animateFloatAsState(tintTarget.green, tween(1100), label = "orb-tint-g")
    val tintB by animateFloatAsState(tintTarget.blue, tween(1100), label = "orb-tint-b")
    val transition = rememberInfiniteTransition(label = "juris-orb-fallback")
    val fallbackPhase by transition.animateFloat(
        initialValue = 0f,
        targetValue = (2f * PI).toFloat(),
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (state) {
                    JurisOrbState.LISTENING -> 2400
                    JurisOrbState.ANALYZING -> 1900
                    JurisOrbState.SEARCHING -> 1500
                    JurisOrbState.GENERATING -> 1250
                    else -> 7600
                },
                easing = LinearEasing
            ),
            repeatMode = RepeatMode.Restart
        ),
        label = "fallback-fluid-phase"
    )
    val fallbackBreath by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(state.pulseDurationMs, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "fallback-breathing"
    )
    var elapsed by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        val start = withFrameNanos { it }
        while (true) {
            withFrameNanos { frame ->
                elapsed = (frame - start) / 1_000_000_000f
            }
        }
    }

    // RuntimeShader is only instantiated on API 33+, where AGSL is supported.
    val runtimeShader = remember {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) runCatching { RuntimeShader(ORB_AGSL) }.getOrNull() else null
    }
    val shaderPaint = remember(runtimeShader) {
        android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { shader = runtimeShader }
    }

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
            val unit = size.minDimension
            val center = center
            if (runtimeShader != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                runtimeShader.setFloatUniform("resolution", size.width, size.height)
                runtimeShader.setFloatUniform("time", elapsed)
                runtimeShader.setFloatUniform("energy", energy)
                runtimeShader.setFloatUniform("pulse", pulse)
                runtimeShader.setFloatUniform("tint", tintR, tintG, tintB)
                runtimeShader.setFloatUniform(
                    "touch",
                    tilt.x.coerceIn(-1f, 1f),
                    tilt.y.coerceIn(-1f, 1f)
                )
                drawIntoCanvas { canvas ->
                    canvas.nativeCanvas.drawRect(0f, 0f, size.width, size.height, shaderPaint)
                }
            } else {
                // Android 7–12 fallback: no shader API, but retain depth, glass and motion.
                val breath = 1f + 0.018f * sin(fallbackPhase) * (0.35f + energy)
                val radius = unit * 0.365f * breath
                val shift = Offset(
                    sin(fallbackPhase * 0.55f) * radius * 0.08f + tilt.x * radius * 0.08f,
                    cos(fallbackPhase * 0.43f) * radius * 0.06f + tilt.y * radius * 0.08f
                )
                drawCircle(
                    brush = Brush.radialGradient(
                        listOf(Color(0x443AABF0), Color(0x22245D91), Color.Transparent),
                        center = center,
                        radius = unit * 0.53f
                    ),
                    radius = unit * 0.53f,
                    center = center
                )
                drawCircle(
                    color = Color(0xFF020B17).copy(alpha = 0.22f),
                    radius = radius,
                    center = center + Offset(unit * 0.02f, unit * 0.04f)
                )
                drawCircle(
                    brush = Brush.radialGradient(
                        0f to Color(0xFF397FA8),
                        0.34f to Color(0xFF16496F),
                        0.72f to Color(0xFF09243D),
                        0.94f to Color(0xFF061426),
                        1f to Color(0xFFB4E9FA).copy(alpha = 0.58f),
                        center = center + shift - Offset(radius * 0.22f, radius * 0.28f),
                        radius = radius * 1.45f
                    ),
                    radius = radius,
                    center = center
                )
                drawCircle(
                    brush = Brush.radialGradient(
                        0f to Color(0xFFD8F7FF).copy(alpha = 0.72f + energy * 0.20f),
                        0.28f to Color(0xFF65C5EA).copy(alpha = 0.42f),
                        0.72f to Color(0xFF1675A7).copy(alpha = 0.12f),
                        1f to Color.Transparent,
                        center = center + shift,
                        radius = radius * (0.66f + fallbackBreath * 0.08f)
                    ),
                    radius = radius * 0.66f,
                    center = center + shift
                )
                drawOval(
                    brush = Brush.radialGradient(
                        0f to Color.White.copy(alpha = 0.40f),
                        0.45f to Color(0xFFD9F5FF).copy(alpha = 0.12f),
                        1f to Color.Transparent,
                        center = center - Offset(radius * 0.40f, radius * 0.52f),
                        radius = radius * 0.48f
                    ),
                    topLeft = center - Offset(radius * 0.76f, radius * 0.88f),
                    size = androidx.compose.ui.geometry.Size(radius * 0.72f, radius * 0.40f)
                )
                drawCircle(
                    color = Color(0xFF9FE4F6).copy(alpha = 0.22f),
                    radius = radius * 0.985f,
                    center = center,
                    style = Stroke(width = unit * 0.006f)
                )
            }
        }
    }
}

/** Drag to shift the apparent refraction; tap to send a short optical pulse. */
@Composable
fun InteractiveJurisOrb(
    state: JurisOrbState,
    modifier: Modifier = Modifier,
    diameter: Dp = 160.dp,
    onDoubleTap: (() -> Unit)? = null
) {
    val latestDoubleTap by rememberUpdatedState(onDoubleTap)
    var touchOffset by remember { mutableStateOf(Offset.Zero) }
    val pulse = remember { androidx.compose.animation.core.Animatable(1f) }
    val scope = rememberCoroutineScope()

    JurisOrb(
        state = state,
        diameter = diameter,
        tilt = touchOffset,
        pulse = pulse.value,
        modifier = modifier
            .pointerInput(Unit) {
                detectDragGestures(
                    onDragEnd = { touchOffset = Offset.Zero },
                    onDragCancel = { touchOffset = Offset.Zero }
                ) { change, dragAmount ->
                    change.consume()
                    touchOffset = Offset(
                        (touchOffset.x + dragAmount.x / 260f).coerceIn(-1f, 1f),
                        (touchOffset.y - dragAmount.y / 260f).coerceIn(-1f, 1f)
                    )
                }
            }
            .pointerInput(onDoubleTap != null) {
                val doubleTap: ((Offset) -> Unit)? = if (onDoubleTap != null) {
                    { latestDoubleTap?.invoke() }
                } else null
                detectTapGestures(
                    onDoubleTap = doubleTap,
                    onTap = {
                        scope.launch {
                            pulse.snapTo(0f)
                            pulse.animateTo(1f, tween(850, easing = FastOutSlowInEasing))
                        }
                    }
                )
            }
    )
}
