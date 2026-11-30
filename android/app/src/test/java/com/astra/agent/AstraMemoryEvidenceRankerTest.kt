package com.astra.agent

import org.junit.Assert.*
import org.junit.Test
import kotlin.random.Random

class AstraMemoryEvidenceRankerTest {
    private fun e(source: String, text: String, score: Int, sequence: Int) =
        AstraGroundedMemory.Evidence(source,text,score,sequence)
    @Test fun strongerDuplicateReplacesEarlierWeakSource() {
        val r=AstraMemoryEvidenceRanker(4)
        r.offer(e("UNVERIFIED","owner code A",1,0))
        r.offer(e("Saved note","owner code A",20,1))
        assertEquals("Saved note",r.snapshot().single().source)
        r.offer(e("Weak later","owner code A",1,2))
        assertEquals("Saved note",r.snapshot().single().source)
    }
    @Test fun exactCaseAndBoundedCapacity() {
        val r=AstraMemoryEvidenceRanker(2)
        r.offer(e("one","code A",10,0));r.offer(e("two","code a",10,1))
        assertEquals(2,r.snapshot().size)
        repeat(1000) { r.offer(e("weak","irrelevant $it",0,it+2)) }
        assertEquals(listOf("code a","code A"),r.snapshot().map { it.excerpt })
    }
    @Test fun streamingMatchesFullOracle() {
        val rng=Random(18112)
        repeat(64) {
            val data=List(400){i->e("source $i","excerpt ${rng.nextInt(40)}",rng.nextInt(30),i)}
            val r=AstraMemoryEvidenceRanker(4)
            data.forEach(r::offer)
            val oracle=data.sortedWith(compareByDescending<AstraGroundedMemory.Evidence>{it.score}.thenByDescending{it.sequence})
                .distinctBy { it.excerpt }.take(4)
            assertEquals(oracle,r.snapshot())
        }
    }
    @Test fun actualExplicitRetrievalPreservesLiteralIdentity() {
        val req=AstraGroundedMemory.Request("project code",true)
        val notes=listOf("Project code is ALPHA","Project code is alpha","Project code is ALPHA")
        val result=AstraGroundedMemory.retrieve(req,notes,emptyList(),emptyList(),emptyList())
        assertEquals(2,result.evidence.size)
        assertTrue(result.evidence.any{it.source=="Saved note #3" && it.excerpt.endsWith("ALPHA")})
        assertTrue(result.evidence.any{it.excerpt.endsWith("alpha")})
        assertEquals(2,result.includedCount(result.modelPrompt()))
    }
}
