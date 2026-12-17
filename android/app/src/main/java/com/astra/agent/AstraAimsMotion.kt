package com.astra.agent

import android.content.Context
import android.provider.Settings
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.material3.Switch
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext

internal object AstraToggleSquashPolicy {
    const val REDUCED_DURATION_MS = 0
    const val NORMAL_DURATION_MS = 120
    const val PRESSED_SCALE = 0.94f
    const val CHECKED_SCALE = 1.015f

    fun scale(pressed: Boolean, checked: Boolean, enabled: Boolean, reducedMotion: Boolean): Float =
        if (!enabled || reducedMotion) 1f
        else if (pressed) PRESSED_SCALE
        else if (checked) CHECKED_SCALE
        else 1f

    fun durationMs(reducedMotion: Boolean): Int =
        if (reducedMotion) REDUCED_DURATION_MS else NORMAL_DURATION_MS

    fun animatorScale(context: Context): Float =
        try {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f
            )
        } catch (_: Exception) {
            1f
        }
}

@Composable
internal fun AstraToggleSquash(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true
) {
    val context = LocalContext.current
    val reducedMotion = AstraToggleSquashPolicy.animatorScale(context) <= 0f
    val interactionSource = remember { MutableInteractionSource() }
    val pressed by interactionSource.collectIsPressedAsState()
    val targetScale = AstraToggleSquashPolicy.scale(
        pressed = pressed,
        checked = checked,
        enabled = enabled,
        reducedMotion = reducedMotion
    )
    val scale by animateFloatAsState(
        targetValue = targetScale,
        animationSpec = tween(durationMillis = AstraToggleSquashPolicy.durationMs(reducedMotion)),
        label = "astra-toggle-squash"
    )
    Switch(
        checked = checked,
        onCheckedChange = onCheckedChange,
        enabled = enabled,
        interactionSource = interactionSource,
        modifier = modifier.graphicsLayer {
            scaleX = scale
            scaleY = scale
        }
    )
}
