package com.astra.agent

import java.math.BigInteger

/**
 * Exact, explicitly submitted bounded tasks. No interpretation of arbitrary
 * natural language, model-authored programs, or execution of code.
 */
internal object AstraBoundedProblemVerifier {
    data class Checked(val result: String, val explanation: String)
    private val congruence = Regex("""Find the least nonnegative integer with remainder ([0-9]{1,6}) modulo ([0-9]{1,6}) and remainder ([0-9]{1,6}) modulo ([0-9]{1,6})\.""")
    private val recurrence = Regex("""Start at \(x,y\)=\((-?[0-9]{1,6}),(-?[0-9]{1,6})\)\. Repeat exactly ([0-9]{1,2}) times, updating simultaneously: x'=\(x\+2\*y\) mod ([0-9]{1,6}); y'=\(2\*x\+y\+1\) mod ([0-9]{1,6})\. What is the final y\?""")
    private val plan = Regex("""Select items: (.+); budget ([0-9]{1,6})\. Maximize value; return maximum value\.""")
    private val item = Regex("""([A-Z][A-Z0-9_]{0,7})\(([0-9]{1,6}),([0-9]{1,6})\)""")

    fun verify(raw: String): Checked? {
        if (raw.length !in 20..650 || raw != raw.trim() || raw.any { it.isISOControl() }) return null
        congruence.matchEntire(raw)?.let { m ->
            val (a,p,b,q) = m.destructured.toList().map { it.toBigInteger() }
            if (p < BigInteger.TWO || q < BigInteger.TWO || a >= p || b >= q) return null
            val g = p.gcd(q)
            val diff = b - a
            if (diff.remainder(g) != BigInteger.ZERO)
                return Checked("NO SOLUTION", "The remainders disagree modulo gcd($p,$q)=$g.")
            val reducedQ = q / g
            val k = if (reducedQ == BigInteger.ONE) BigInteger.ZERO
                else ((diff / g).mod(reducedQ) * (p / g).modInverse(reducedQ)).mod(reducedQ)
            val value = a + p * k
            check(value.mod(p) == a && value.mod(q) == b && value >= BigInteger.ZERO && value < p * reducedQ)
            return Checked(value.toString(), "Verified both remainders; the solution is least nonnegative modulo ${p * reducedQ}.")
        }
        recurrence.matchEntire(raw)?.let { m ->
            val (x0,y0,n,p,q) = m.destructured.toList().map { it.toLong() }
            if (p != q || p !in 2..999999 || n !in 1..24) return null
            var x = Math.floorMod(x0,p)
            var y = Math.floorMod(y0,p)
            repeat(n.toInt()) {
                val nx = Math.floorMod(x + 2*y,p)
                val ny = Math.floorMod(2*x + y + 1,p)
                x = nx; y = ny
            }
            return Checked(y.toString(), "Recomputed $n simultaneous updates modulo $p; final state ($x,$y).")
        }
        plan.matchEntire(raw)?.let { m ->
            val budget = m.groupValues[2].toLong()
            val parts = m.groupValues[1].split(", ")
            if (parts.size !in 1..16) return null
            val items = parts.map { part ->
                val a = item.matchEntire(part) ?: return null
                Triple(a.groupValues[1],a.groupValues[2].toLong(),a.groupValues[3].toLong())
            }
            if (items.map { it.first }.distinct().size != items.size || items.any { it.second == 0L }) return null
            var best = 0L
            var bestCost = 0L
            var bestMask = 0
            for (mask in 0 until (1 shl items.size)) {
                var cost = 0L; var value = 0L
                items.forEachIndexed { i, a -> if (mask and (1 shl i) != 0) { cost += a.second; value += a.third } }
                if (cost <= budget && (value > best || (value == best && cost < bestCost))) {
                    best = value; bestCost = cost; bestMask = mask
                }
            }
            val chosen = items.filterIndexed { i, _ -> bestMask and (1 shl i) != 0 }.joinToString(", ") { it.first }.ifEmpty { "none" }
            return Checked(best.toString(), "Exhaustively compared ${1 shl items.size} subsets; one optimal selection: $chosen (cost $bestCost).")
        }
        return null
    }

    fun report(checked: Checked, previous: String? = null): String? {
        val answer = previous?.trim()
        if (answer != null && !Regex("""(?:-?[0-9]{1,19}|NO SOLUTION)""").matches(answer)) return null
        val agrees = if (answer == null) false else if (checked.result == "NO SOLUTION") answer == checked.result
            else answer.toBigIntegerOrNull() == checked.result.toBigInteger()
        val verdict = if (answer == null) "result: ${checked.result}." else if (agrees) "correct." else "incorrect; corrected result: ${checked.result}."
        return "INDEPENDENT BOUNDED PROBLEM CHECK — $verdict\n${checked.explanation}\nOnly the explicit submitted problem was verified; no arbitrary prose or model translation was certified."
    }
}
