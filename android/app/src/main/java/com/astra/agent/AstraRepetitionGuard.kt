package com.astra.agent

/**
 * Experimental content-local repeated-suffix detector. Four exact adjacent
 * copies of a nontrivial 8..80 UTF-16-unit block trigger a sticky stop.
 * No prompt inspection, answer extraction, or persistent content.
 * Deliberate repetition can trigger; this is not a correctness verifier.
 * Keep disabled until representative and physical-device validation.
 */
internal class AstraRepetitionGuard {
    private val tail = StringBuilder(MAX_WINDOW)
    private var triggered = false

    fun accept(chunk: String): Boolean {
        if (triggered) return true
        for (c in chunk) {
            if (tail.length == MAX_WINDOW) tail.deleteCharAt(0)
            tail.append(c)
            if (matches()) {
                triggered = true
                return true
            }
        }
        return false
    }

    private fun matches(): Boolean {
        val end = tail.length
        for (period in MIN_PERIOD..minOf(MAX_PERIOD, end / COPIES)) {
            val start = end - COPIES * period
            var equal = true
            for (i in start + period until end) {
                if (tail[i] != tail[i - period]) {
                    equal = false
                    break
                }
            }
            if (!equal) continue
            // Reject trivial whitespace or short alternating patterns.
            val distinct = CharArray(4)
            var count = 0
            for (i in end - period until end) {
                val c = tail[i]
                if (c.isWhitespace() || (0 until count).any { distinct[it] == c }) continue
                distinct[count++] = c
                if (count == distinct.size) return true
            }
        }
        return false
    }

    class Detected : IllegalStateException("Experimental repeated generation detected.")

    companion object {
        const val MIN_PERIOD = 8
        const val MAX_PERIOD = 80
        const val COPIES = 4
        const val MAX_WINDOW = MAX_PERIOD * COPIES
    }
}
