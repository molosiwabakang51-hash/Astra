package com.astra.agent

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AstraFinanceEducationTest {
    @Test fun originalShillerQuestionUsesVerifiedOfflineIdentity() {
        val response = AstraFinanceEducation.respond(
            "what does Shiller say about irrational exuberance"
        )!!
        assertTrue(response.contains("Robert J. Shiller"))
        assertTrue(response.contains("Irrational Exuberance (2000)"))
        assertTrue(response.contains("investor psychology"))
        assertTrue(response.contains("Princeton University Press"))
        assertFalse(response.contains("University of Chicago"))
    }

    @Test fun handsetDirectAuthorQuestionNeverInventsOwnerCorrection() {
        for (prompt in listOf(
            "Who wrote Irrational Exuberance",
            "Who wrote Irrational Exuberance?",
            "Who is the author of the book Irrational Exuberance?"
        )) {
            val answer = AstraFinanceEducation.respond(prompt)!!
            assertTrue(answer.contains("Robert J. Shiller wrote Irrational Exuberance"))
            assertFalse(answer.contains("Niall Shiller"))
            assertFalse(answer.startsWith("Correct."))
        }
    }

    @Test fun shortOwnerCorrectionDoesNotInventNiallShiller() {
        val response = AstraFinanceEducation.respond("Robert Stiller?")!!
        assertTrue(response.contains("Robert J. Shiller"))
        assertTrue(response.contains("not Niall Shiller"))
        assertTrue(AstraFinanceEducation.respond("Niall Shiller?")!!
            .contains("Robert J. Shiller"))
        assertNull(AstraFinanceEducation.respond("Tell me about Ben Stiller"))
        assertNull(AstraFinanceEducation.respond("What did my Shiller book say?"))
    }

    @Test fun compoundInterestQuestionFromUserScreenshotWorksWithoutModel() {
        val reply = AstraFinanceEducation.respond("explain compound interest")
        assertNotNull(reply)
        assertTrue(reply!!.contains("P1,331"))
        assertTrue(reply.contains("P331"))
        assertTrue(reply.contains("(1 + r/n)^(n×t)"))
    }

    @Test fun commonNaturalLanguageQuestionFormsWork() {
        val queries = listOf(
            "What is compound interest?",
            "Please explain compound interest.",
            "Can you explain compound interest?",
            "Teach me about compound interest",
            "Help me understand compound interest!",
            "What is yield to maturity?",
            "Explain modified duration",
            "Explain bond convexity",
            "Define dividend yield",
            "What is diversification?",
            "Explain the present value",
            "What is an annuity?",
            "Explain inflation",
            "What is the time value of money?",
            "Explain the risk-return trade-off"
        )
        queries.forEach { query ->
            assertNotNull("Should answer: $query", AstraFinanceEducation.respond(query))
        }
    }

    @Test fun doesNotReplacePrivateQuestionsOrCommandsWithGenericContent() {
        assertNull(AstraFinanceEducation.respond("add task study compound interest"))
        assertNull(AstraFinanceEducation.respond("remember compound interest matters"))
        assertNull(AstraFinanceEducation.respond("What is my investment return?"))
        assertNull(AstraFinanceEducation.respond("Explain my bond duration"))
        assertNull(AstraFinanceEducation.respond("Explain this portfolio diversification"))
        assertNull(AstraFinanceEducation.respond("calculate compound interest"))
        assertNull(AstraFinanceEducation.respond("What is the latest stock price?"))
        assertNull(AstraFinanceEducation.respond(""))
        assertNull(AstraFinanceEducation.respond("Hello"))
    }

    @Test fun customizedFinanceExplanationsDoNotCollapseIntoShortGlossary() {
        val detailedRequests = listOf(
            "Explain compound interest in detail",
            "Explain bond duration with 5 worked examples",
            "Could you explain convexity step-by-step?",
            "Compare Macaulay duration versus modified duration",
            "Please explain the difference between nominal and real returns",
            "Explain annuities in Russian",
            "What is dividend yield in French?",
            "Help me understand compound interest using an equation",
            "Explain inflation for a beginner",
            "Explain yield to maturity, including calculations",
            "Please explain diversification with a case study",
            "What is leverage? Show examples",
            "Explain portfolio diversification using a table",
            "Explain compound interest with practice questions and a quiz"
        )
        detailedRequests.forEach { request ->
            assertNull(
                "A customized request must go to Qwen3, not the static glossary: $request",
                AstraFinanceEducation.respond(request)
            )
        }
    }

    @Test fun shortDefinitionsRemainAvailableWithoutModel() {
        for (request in listOf(
            "Explain compound interest",
            "What is yield to maturity?",
            "What is leverage exactly?",
            "What is the time value of money?",
            "Explain risk and return",
            "Explain foreign exchange risk"
        )) {
            assertNotNull(
                "A short glossary question should work without a model: $request",
                AstraFinanceEducation.respond(request)
            )
        }
        assertNotNull(AstraFinanceEducation.respond(
            "what are bonds and how can I invest in American bonds while in Africa?"
        ))
    }

    @Test fun accurateDurationAndYieldDistinctions() {
        val duration = AstraFinanceEducation.respond("explain bond duration")!!
        assertTrue(duration.contains("1-percentage-point"))
        assertTrue(duration.contains("before convexity"))
        val ytm = AstraFinanceEducation.respond("What is YTM")!!
        assertTrue(ytm.contains("not the coupon rate"))
        assertTrue(ytm.contains("Realized return may differ"))
    }

    @Test fun leverageExampleShowsEquityMagnificationAndDownside() {
        val reply = AstraFinanceEducation.respond("what is leverage exactly?")!!
        assertTrue(reply.contains("20% gain"))
        assertTrue(reply.contains("20% loss"))
        assertTrue(reply.contains("50% fall"))
        assertTrue(reply.contains("Margin calls"))
    }

    @Test fun investingInUsdDoesNotClaimCurrencyRiskDisappears() {
        val reply = AstraFinanceEducation.respond("Explain foreign exchange risk")!!
        assertTrue(reply.contains("does NOT eliminate currency risk"))
        assertTrue(reply.contains("home-currency"))
        assertTrue(reply.contains("Currency hedging"))
    }

    @Test fun usBondsFromAfricaDoesNotAssumeUniversalBrokerAccess() {
        val question = "what are bonds and how can I invest in American bonds while in Africa?"
        val reply = AstraFinanceEducation.respond(question)!!
        assertTrue(reply.contains("country of residence"))
        assertTrue(reply.contains("does NOT remove currency risk"))
        assertTrue(reply.contains("cannot be verified while offline"))
        assertTrue(reply.contains("broker"))
    }

    @Test fun detailedFinanceSystemPromptWarnsAgainstFalseFxAndBrokerClaims() {
        val prompt = AstraConversationContext.systemPrompt()
        assertTrue(prompt.contains("USD eliminates exchange-rate risk"))
        assertTrue(prompt.contains("broker"))
        assertTrue(prompt.contains("must be verified"))
    }

    @Test fun noClaimsOfGuaranteedReturn() {
        val y = AstraFinanceEducation.respond("What is dividend yield?")!!
        assertTrue(y.contains("Dividends are not guaranteed"))
        val r = AstraFinanceEducation.respond("Explain risk and return")!!
        assertTrue(r.contains("does not guarantee"))
        assertFalse(r.contains("guaranteed higher"))
    }

    @org.junit.Test fun workedProblemsAreNotAnsweredWithADefinition() {
        org.junit.Assert.assertNull(AstraFinanceEducation.respond(
            "What is P1000 worth after 3 years at 10% simple interest?"))
        org.junit.Assert.assertNotNull(AstraFinanceEducation.respond("What is simple interest?"))
    }
}
