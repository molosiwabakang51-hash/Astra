package com.astra.agent

import org.junit.Assert.*
import org.junit.Test
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.atomic.AtomicBoolean

class AstraRepetitionGuardTest {
    @Test fun detectsExactLoopsAcrossArbitraryChunkBoundaries() {
        val repeated = "A reasoning sentence.\n" + "Result=25;".repeat(4)
        for (size in 1..repeated.length) {
            val guard = AstraRepetitionGuard()
            assertTrue("chunk size $size", repeated.chunked(size).any { guard.accept(it) })
            assertTrue(guard.accept(""))
        }
    }
    @Test fun fewerCopiesAndDifferentAnswersRemainUntouched() {
        for (value in listOf("Result=25;".repeat(3),
            "Result=25;Result=26;Result=27;Result=28;",
            "A normal explanation with no repeated conclusion.",
            " ".repeat(1000), "ab".repeat(1000), "==".repeat(1000))) {
            assertFalse(value.take(60), AstraRepetitionGuard().accept(value))
        }
    }
    @Test fun worksAfterLongDistinctPrefixAndOnMultilingualText() {
        val guard = AstraRepetitionGuard()
        for (i in 1..1000) assertFalse(guard.accept("row-" + i + ": " + (i*i) + "\n"))
        val block = "Результат=42;"
        assertFalse(guard.accept(block.repeat(3)))
        assertTrue(guard.accept(block))
    }
    @Test fun guardIsPerGenerationAndNeverCertifiesContent() {
        val guard = AstraRepetitionGuard()
        assertTrue(guard.accept("wrong: 99;".repeat(4)))
        assertFalse(AstraRepetitionGuard().accept("wrong: 99;"))
        assertTrue(AstraInterruptedReply.isIncomplete(AstraInterruptedReply.REPETITIVE_REPLY))
        assertEquals("Why?", AstraResponseRetry.eligibleQuestion(listOf(
            AstraResponseRetry.Message("You", "Why?"),
            AstraResponseRetry.Message("Astra", AstraInterruptedReply.REPETITIVE_REPLY)
        ), false))
    }
    @Test fun flowUnwindsBeforeExclusiveOwnerIsReleased() = runBlocking {
        repeat(20) {
            val guard = AstraRepetitionGuard()
            val lock = Mutex()
            val unwound = AtomicBoolean(false)
            val abort = AtomicBoolean(false)
            var caught = false
            lock.withLock {
                try {
                    withTimeoutOrNull(2_000) {
                        flow {
                            try {
                                repeat(4) { emit("Result=25;") }
                                awaitCancellation()
                            } finally { unwound.set(true) }
                        }.flowOn(Dispatchers.Default).collect {
                            if (guard.accept(it)) {
                                abort.set(true)
                                throw AstraRepetitionGuard.Detected()
                            }
                        }
                    }
                } catch (e: AstraRepetitionGuard.Detected) {
                    assertTrue(unwound.get())
                    assertTrue(abort.get())
                    assertTrue(lock.isLocked)
                    caught = true
                }
                assertTrue(caught)
            }
            assertFalse(lock.isLocked)
        }
    }
    @Test fun intentionalRepetitionIsAKnownFalsePositiveRisk() {
        assertTrue(AstraRepetitionGuard().accept("hello world ".repeat(4)))
    }
}
