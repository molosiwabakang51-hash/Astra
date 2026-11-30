package com.astra.agent

/**
 * Bounded streaming top-k distinct excerpts. Exact case-sensitive identity
 * avoids collapsing case-sensitive identifiers or different literal values.
 * Later stronger evidence may replace an earlier duplicate; no unbounded
 * archive-wide seen set or implicit cross-conversation correction.
 */
internal class AstraMemoryEvidenceRanker(private val capacity: Int) {
    init { require(capacity in 1..16) }
    private val order = compareByDescending<AstraGroundedMemory.Evidence> { it.score }
        .thenByDescending { it.sequence }
    private val best = mutableListOf<AstraGroundedMemory.Evidence>()

    fun offer(candidate: AstraGroundedMemory.Evidence) {
        val duplicate = best.indexOfFirst { it.excerpt == candidate.excerpt }
        if (duplicate >= 0) {
            if (order.compare(candidate, best[duplicate]) < 0) best[duplicate] = candidate
        } else {
            best.add(candidate)
        }
        best.sortWith(order)
        if (best.size > capacity) best.removeAt(best.lastIndex)
    }

    fun snapshot(): List<AstraGroundedMemory.Evidence> = best.toList()
}
