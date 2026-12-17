package com.astra.agent

/**
 * Last successful local Qwen request timing. Captures monotonic durations
 * and native output chunk counts ONLY — never prompts, tokens, paths, model
 * hashes, chat IDs or other owner content.
 *
 * First native output may contain hidden Qwen thinking tokens, so it is NOT
 * necessarily the first user-visible character. Native chunks are not tokens.
 */
internal object AstraInferenceTiming {
    data class Sample(
        val firstNativeChunkMs: Long,
        val requestTotalMs: Long,
        val nativeChunks: Int,
        val firstVisiblePublicationMs: Long? = null,
        val modelLoadRequired: Boolean = false
    )

    fun sample(
        startedNs: Long,
        firstNativeNs: Long?,
        finishedNs: Long,
        nativeChunks: Int,
        firstVisibleNs: Long? = null,
        modelLoadRequired: Boolean = false
    ): Sample? {
        // System.nanoTime() has an arbitrary origin and can be negative.
        // Validate ordering, not the sign of the monotonic timestamps.
        if (firstNativeNs == null || nativeChunks <= 0 ||
            finishedNs < firstNativeNs || firstNativeNs < startedNs
        ) return null
        return Sample(
            firstNativeChunkMs = (firstNativeNs - startedNs) / 1_000_000L,
            requestTotalMs = (finishedNs - startedNs) / 1_000_000L,
            nativeChunks = nativeChunks,
            firstVisiblePublicationMs = firstVisibleNs?.takeIf {
                it >= firstNativeNs && it <= finishedNs
            }?.let { (it - startedNs) / 1_000_000L },
            modelLoadRequired = modelLoadRequired
        )
    }

    fun describe(sample: Sample?): String =
        if (sample == null) {
            "No successful native generation timed in this app process."
        } else {
            "Last successful offline AI request: " +
                "first native output after ${sample.firstNativeChunkMs} ms; " +
                "first visible publication ${sample.firstVisiblePublicationMs?.let { "after $it ms" } ?: "not measured"}; " +
                "full request ${sample.requestTotalMs} ms; " +
                "${sample.nativeChunks} native output chunks. " +
                "Includes model startup if needed. Native chunks are not tokens, " +
                "and first native output is not necessarily the first visible text. " +
                "No chat content was recorded."
        }

    class RecentSamples(private val capacity: Int = 20) {
        private val samples = ArrayList<Sample>()

        init {
            require(capacity > 0)
        }

        @Synchronized
        fun record(sample: Sample) {
            samples.add(sample)
            if (samples.size > capacity) samples.removeAt(0)
        }

        @Synchronized
        fun describe(): String {
            if (samples.isEmpty()) return "No recent successful timing samples."
            val loadRequired = samples.filter { it.modelLoadRequired }
            val reused = samples.filterNot { it.modelLoadRequired }
            return buildList {
                if (loadRequired.isNotEmpty()) {
                    add(describeGroup("native model load required", loadRequired))
                }
                if (reused.isNotEmpty()) {
                    add(describeGroup("loaded native model reused", reused))
                }
            }.joinToString("\n") { "Recent $it" } +
                "\nPercentiles use nearest-rank P50/P95; only the last $capacity " +
                "successful requests are retained in memory."
        }

        private fun describeGroup(label: String, group: List<Sample>): String {
            val visible = group.mapNotNull { it.firstVisiblePublicationMs }
            return "$label (n=${group.size}): " +
                "${range("first native output", group.map { it.firstNativeChunkMs })}; " +
                "${range("first visible publication", visible)}; " +
                range("full request", group.map { it.requestTotalMs })
        }

        private fun range(label: String, values: List<Long>): String {
            if (values.isEmpty()) return "$label unavailable (n=0)"
            val sorted = values.sorted()
            fun nearestRank(fraction: Double): Long {
                val index = (kotlin.math.ceil(fraction * sorted.size).toInt() - 1)
                    .coerceIn(0, sorted.lastIndex)
                return sorted[index]
            }
            return "$label P50 ${nearestRank(0.50)} ms / " +
                "P95 ${nearestRank(0.95)} ms (n=${values.size})"
        }
    }
}
