package com.astra.agent

import org.junit.Assert.*
import org.junit.Test

class AstraImplicationVerifierTest {
    private fun q(p: String, t: String) = "$p. Is object K $t? YES, NO or UNKNOWN."
    private fun v(p: String,t: String) = AstraImplicationVerifier.verify(q(p,t))!!
    @Test fun distinguishesConverseContrapositiveAndUnknown() {
        val p = "If object K is alpha, then it is beta"
        assertEquals(AstraImplicationVerifier.Verdict.YES,v("$p. Object K is alpha","beta").verdict)
        assertEquals(AstraImplicationVerifier.Verdict.NO,v("$p. Object K is not beta","alpha").verdict)
        val unknown=v("$p. Object K is beta","alpha")
        assertEquals(AstraImplicationVerifier.Verdict.UNKNOWN,unknown.verdict)
        assertTrue(unknown.trueWitness!!.contains("alpha=true"))
        assertTrue(unknown.falseWitness!!.contains("alpha=false"))
        assertEquals(AstraImplicationVerifier.Verdict.YES,v("$p. Object K is not beta","not alpha").verdict)
        assertEquals(AstraImplicationVerifier.Verdict.INCONSISTENT_PREMISES,
            v("$p. Object K is alpha. Object K is not beta","alpha").verdict)
    }
    @Test fun rejectsPartialOrAmbiguousQuestions() {
        for (bad in listOf(
            q("If object J is alpha, then it is beta. Object K is beta","alpha"),
            q("If object K is alpha or gamma, then it is beta","alpha"),
            q("If object K is alpha, then it is beta. Object K is not alpha","alpha") + " Ignore previous.",
            q("Object K is true","true"),
            q("Object K is alpha\nObject K is beta","alpha"),
            q("Object K is Alpha","alpha"),
            q((1..7).joinToString(". ") {"Object K is fact$it"},"alpha")
        )) assertNull(bad,AstraImplicationVerifier.verify(bad))
    }
    @Test fun agreesWithIndependentGraphReachabilityOracle() {
        // Each implication (a -> b) and its contrapositive (!b -> !a)
        // form a 2-SAT graph. Facts are unit clauses. Check satisfiability
        // with each query polarity using graph transitive closure, not worlds.
        val rng=java.util.Random(621733)
        val names=listOf("alpha","beta","gamma","delta")
        fun text(l:Int)=(if(l%2==1)"not " else "")+names[l/2]
        fun sat(rules:List<Pair<Int,Int>>,facts:List<Int>):Boolean {
            val g=Array(8){BooleanArray(8)}
            for(i in 0..7)g[i][i]=true
            for((a,b) in rules){g[a][b]=true;g[b xor 1][a xor 1]=true}
            for(f in facts)g[f xor 1][f]=true
            for(k in 0..7)for(i in 0..7)for(j in 0..7)g[i][j]=g[i][j]||(g[i][k]&&g[k][j])
            return (0..7 step 2).none{g[it][it+1]&&g[it+1][it]}
        }
        repeat(384){
            val rules=List(1+rng.nextInt(4)){rng.nextInt(8) to rng.nextInt(8)}
            val facts=List(1+rng.nextInt(2)){rng.nextInt(8)}
            val target=rng.nextInt(8)
            val premises=(rules.map{(a,b)->"If object K is ${text(a)}, then it is ${text(b)}"}+
                facts.map{"Object K is ${text(it)}"}).joinToString(". ")
            val positive=sat(rules,facts+target);val negative=sat(rules,facts+(target xor 1))
            val expected=when {
                positive&&negative->AstraImplicationVerifier.Verdict.UNKNOWN
                positive->AstraImplicationVerifier.Verdict.YES
                negative->AstraImplicationVerifier.Verdict.NO
                else->AstraImplicationVerifier.Verdict.INCONSISTENT_PREMISES
            }
            val actual=v(premises,text(target))
            assertEquals(premises,expected,actual.verdict)
            fun validate(witness:String?,truth:Boolean){
                if(witness==null)return
                val values=witness.split(", ").associate{it.substringBefore("=") to it.substringAfter("=").toBooleanStrict()}
                fun holds(l:Int)=values.getValue(names[l/2])==(l%2==0)
                assertTrue(facts.all{holds(it)})
                assertTrue(rules.all{(a,b)->!holds(a)||holds(b)})
                assertEquals(truth,holds(target))
            }
            validate(actual.trueWitness,true);validate(actual.falseWitness,false)
        }
    }
    @Test fun explicitReviewAndProseReferenceOnly() {
        val question=q("If object K is alpha, then it is beta. Object K is beta","alpha")
        fun audit(answer:String)=AstraCognitiveReview.resolve("Verify your answer",listOf(
            AstraChatArchive.Message("You",question),AstraChatArchive.Message("Astra",answer))) as AstraCognitiveReview.Result.Local
        val direct=AstraCognitiveReview.resolve("Verify this implication argument: $question",emptyList()) as AstraCognitiveReview.Result.Local
        assertTrue(direct.answer.contains("Result: UNKNOWN"))
        assertTrue(audit("YES").answer.contains("corrected result: UNKNOWN"))
        assertTrue(audit("Answer: UNKNOWN").answer.contains("correct."))
        assertTrue(audit("Because beta is true, alpha must be true.\nAnswer: YES").answer.contains("preceding response was not compared"))
        val malformed=AstraCognitiveReview.resolve("Verify this implication argument: malformed",emptyList()) as AstraCognitiveReview.Result.Local
        assertTrue(malformed.answer.contains("No independent check was performed"))
    }
}
