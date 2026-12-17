package com.astra.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AstraAimsMotionTest {
    @Test fun toggleSquashIsCenteredAndDisabledForReducedMotion() {
        assertEquals(1f, AstraToggleSquashPolicy.scale(
            pressed = false, checked = true, enabled = true, reducedMotion = true
        ), 0f)
        assertEquals(1f, AstraToggleSquashPolicy.scale(
            pressed = true, checked = true, enabled = false, reducedMotion = false
        ), 0f)
        assertEquals(AstraToggleSquashPolicy.PRESSED_SCALE, AstraToggleSquashPolicy.scale(
            pressed = true, checked = true, enabled = true, reducedMotion = false
        ), 0f)
        assertEquals(AstraToggleSquashPolicy.CHECKED_SCALE, AstraToggleSquashPolicy.scale(
            pressed = false, checked = true, enabled = true, reducedMotion = false
        ), 0f)
    }

    @Test fun toggleSquashKeepsAnimationsShortAndInterruptible() {
        assertEquals(0, AstraToggleSquashPolicy.durationMs(reducedMotion = true))
        assertTrue(AstraToggleSquashPolicy.durationMs(reducedMotion = false) in 1..120)
    }
}
