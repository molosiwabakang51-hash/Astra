package com.astra.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AstraInferenceTimingTest {
    @Test fun recordsOnlyMonotonicNumericDurations() {
        val start = 2_000_000_000L
        val first = start + 850_000_000L
        val finished = start + 2_300_000_000L
        val sample = AstraInferenceTiming.sample(start, first, finished, 42)!!
        assertEquals(850, sample.firstNativeChunkMs)
        assertEquals(2300, sample.requestTotalMs)
        assertEquals(42, sample.nativeChunks)
        val description = AstraInferenceTiming.describe(sample)
        assertTrue(description.contains("850 ms"))
        assertTrue(description.contains("2300 ms"))
        assertTrue(description.contains("42 native output chunks"))
        assertTrue(description.contains("not tokens"))
        assertFalse(description.contains("/storage/"))
    }

    @Test fun failedOrInterruptedGenerationProducesNoSuccessRecord() {
        assertNull(AstraInferenceTiming.sample(100, null, 900, 5))
        assertNull(AstraInferenceTiming.sample(100, 101, 99, 5))
        assertNull(AstraInferenceTiming.sample(100, 101, 900, 0))
        assertNull(AstraInferenceTiming.sample(100, 99, 900, 5))
        assertEquals(
            1L, AstraInferenceTiming.sample(-2_000_000, -1_000_000, 0, 1)!!
                .firstNativeChunkMs
        )
        assertTrue(AstraInferenceTiming.describe(null).contains("No successful"))
    }

    @Test fun visiblePublicationIsSeparateAndOptional() {
        val sample = AstraInferenceTiming.sample(0, 1_000_000, 9_000_000, 3, 5_000_000)!!
        assertEquals(5L, sample.firstVisiblePublicationMs!!)
        assertTrue(AstraInferenceTiming.describe(sample).contains("first visible publication after 5 ms"))
        assertNull(AstraInferenceTiming.sample(0, 1_000_000, 9_000_000, 3)!!.firstVisiblePublicationMs)
        assertNull(AstraInferenceTiming.sample(0, 1_000_000, 9_000_000, 3, 10_000_000)!!.firstVisiblePublicationMs)
    }

    @Test fun doesNotInventRatesFromChunkCounts() {
        val report = AstraInferenceTiming.describe(
            AstraInferenceTiming.sample(0, 2_000_000, 10_000_000, 100)
        )
        assertFalse(report.contains("tokens/second"))
        assertFalse(report.contains("tokens/sec"))
        assertTrue(report.contains("first native output"))
    }

    @Test fun recentPercentilesSeparateModelLoadsFromLoadedSessionReuse() {
        val recent = AstraInferenceTiming.RecentSamples(capacity = 5)
        listOf(100L, 200L, 300L).forEach { firstOutput ->
            recent.record(
                AstraInferenceTiming.Sample(
                    firstNativeChunkMs = firstOutput,
                    requestTotalMs = firstOutput + 400,
                    nativeChunks = 10,
                    firstVisiblePublicationMs = firstOutput + 50,
                    modelLoadRequired = true
                )
            )
        }
        listOf(10L, 20L).forEach { firstOutput ->
            recent.record(
                AstraInferenceTiming.Sample(
                    firstNativeChunkMs = firstOutput,
                    requestTotalMs = firstOutput + 40,
                    nativeChunks = 5,
                    firstVisiblePublicationMs = firstOutput + 5
                )
            )
        }

        val report = recent.describe()
        assertTrue(report.contains("native model load required (n=3)"))
        assertTrue(report.contains("first native output P50 200 ms / P95 300 ms"))
        assertTrue(report.contains("first visible publication P50 250 ms / P95 350 ms"))
        assertTrue(report.contains("full request P50 600 ms / P95 700 ms"))
        assertTrue(report.contains("loaded native model reused (n=2)"))
        assertTrue(report.contains("first native output P50 10 ms / P95 20 ms"))
        assertTrue(report.contains("full request P50 50 ms / P95 60 ms"))
        assertTrue(report.contains("only the last 5 successful requests"))
    }

    @Test fun recentTimingHistoryIsBoundedAndEmptyVisibleDataStaysUnavailable() {
        val recent = AstraInferenceTiming.RecentSamples(capacity = 2)
        assertEquals("No recent successful timing samples.", recent.describe())
        repeat(3) { index ->
            recent.record(
                AstraInferenceTiming.Sample(
                    firstNativeChunkMs = (index + 1).toLong(),
                    requestTotalMs = (index + 10).toLong(),
                    nativeChunks = 1
                )
            )
        }

        val report = recent.describe()
        assertTrue(report.contains("loaded native model reused (n=2)"))
        assertTrue(report.contains("first native output P50 2 ms / P95 3 ms"))
        assertTrue(report.contains("first visible publication unavailable (n=0)"))
        assertTrue(report.contains("only the last 2 successful requests"))
        assertFalse(report.contains("first native output P50 1 ms"))
    }
}
