package com.astra.agent

/**
 * Three-valued review of one explicitly named object's literal predicates.
 * NO means the negation is entailed, not merely that the query fails to follow.
 * All words are uninterpreted predicates; no external facts or NL inference.
 * Entire anchored input, <=8 predicates, <=6 statements, <=256 worlds.
 */
internal object AstraImplicationVerifier {
    enum class Verdict { YES, NO, UNKNOWN, INCONSISTENT_PREMISES }
    data class Check(val verdict: Verdict, val satisfying: Int, val assignments: Int,
        val trueWitness: String?, val falseWitness: String?)

    private val rule = Regex("""If object ([A-Z]) is (not )?([a-z][a-z0-9]{1,23}), then it is (not )?([a-z][a-z0-9]{1,23})""")
    private val fact = Regex("""Object ([A-Z]) is (not )?([a-z][a-z0-9]{1,23})""")
    private val query = Regex("""Is object ([A-Z]) (not )?([a-z][a-z0-9]{1,23})\? YES, NO or UNKNOWN\.""")
    private val reserved = setOf("not","yes","no","unknown","true","false","and","or","the","then","if","is","it","object","only","never","always","none","some","all","either","neither","both")
    private data class Literal(val bit: Int, val positive: Boolean) {
        fun holds(mask: Int) = ((mask and (1 shl bit)) != 0) == positive
    }

    fun verify(question: String): Check? {
        if (question.length !in 35..650 || question.any { it.code < 32 || it.code > 126 }) return null
        val parts = question.trim().split(". ")
        // Last component contains the literal "YES, NO or UNKNOWN." suffix.
        if (parts.size !in 2..7) return null
        val q = query.matchEntire(parts.last()) ?: return null
        val objectName = q.groupValues[1]
        val names = linkedMapOf<String, Int>()
        fun literal(negative: String, name: String): Literal? {
            if (name in reserved) return null
            val bit = names[name] ?: run {
                if (names.size >= 8) return null
                names.size.also { names[name] = it }
            }
            return Literal(bit, negative.isEmpty())
        }
        val rules = mutableListOf<Pair<Literal,Literal>>()
        val facts = mutableListOf<Literal>()
        for (part in parts.dropLast(1)) {
            val r = rule.matchEntire(part)
            if (r != null) {
                if (r.groupValues[1] != objectName) return null
                val a = literal(r.groupValues[2],r.groupValues[3]) ?: return null
                val b = literal(r.groupValues[4],r.groupValues[5]) ?: return null
                rules.add(a to b)
            } else {
                val f = fact.matchEntire(part) ?: return null
                if (f.groupValues[1] != objectName) return null
                facts.add(literal(f.groupValues[2],f.groupValues[3]) ?: return null)
            }
        }
        val target = literal(q.groupValues[2],q.groupValues[3]) ?: return null
        val total = 1 shl names.size
        var satisfying = 0
        var yes: Int? = null
        var no: Int? = null
        for (mask in 0 until total) {
            if (!facts.all { it.holds(mask) } ||
                !rules.all { (a,b) -> !a.holds(mask) || b.holds(mask) }) continue
            satisfying++
            if (target.holds(mask)) { if (yes == null) yes = mask }
            else if (no == null) no = mask
        }
        fun witness(mask: Int?) = mask?.let { m ->
            names.entries.joinToString(", ") { (name, bit) -> "$name=" + ((m and (1 shl bit)) != 0) }
        }
        val verdict = when {
            satisfying == 0 -> Verdict.INCONSISTENT_PREMISES
            no == null -> Verdict.YES
            yes == null -> Verdict.NO
            else -> Verdict.UNKNOWN
        }
        return Check(verdict,satisfying,total,witness(yes),witness(no))
    }

    fun report(checked: Check, previous: String? = null): String? {
        val scalar = previous?.trim()?.removePrefix("Answer: ")?.trimEnd('.', '!')?.uppercase(java.util.Locale.ROOT)
        if (previous != null && scalar !in setOf("YES","NO","UNKNOWN")) return null
        val detail = if (checked.verdict == Verdict.INCONSISTENT_PREMISES)
            "The premises are inconsistent. No substantive YES, NO or UNKNOWN result is established."
        else {
            val result = checked.verdict.name
            val head = if (previous == null) "Result: $result."
                else if (scalar == result) "correct." else "incorrect; corrected result: $result."
            head + when (checked.verdict) {
                Verdict.YES -> " Every satisfying assignment makes the query true."
                Verdict.NO -> " Every satisfying assignment makes the query false."
                Verdict.UNKNOWN -> " Both are possible. True witness: ${checked.trueWitness}; false witness: ${checked.falseWitness}."
                else -> error("unreachable")
            }
        }
        return "INDEPENDENT IMPLICATION CHECK — $detail\n" +
            "Examined ${checked.assignments} assignments; ${checked.satisfying} satisfy the premises. " +
            "Only the explicitly stated single-object literal predicates were checked."
    }
}
