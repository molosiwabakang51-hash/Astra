package com.astra.agent

/**
 * Conservative on-device routing between Qwen3's /think and /no_think.
 *
 * Automatic mode is OWNER-OPT-IN and disabled by default until phone A/B
 * evidence shows a net benefit. Small models can exhaust their answer budget
 * in /think; this policy is not a correctness guarantee.
 */
internal object AstraAdaptiveReasoning {
    private val planning = Regex(
        """\b(?:compare|evaluate|assess|weigh)\b.*\b""" +
            """(?:tradeoffs?|risks?|constraints?|assumptions?|alternatives?)\b""",
        RegexOption.IGNORE_CASE
    )
    private val multistep = Regex(
        """\b(?:first|step one|step 1)\b.{0,180}\b(?:then|next|step two|step 2)\b""",
        RegexOption.IGNORE_CASE
    )
    private val conditional = Regex(
        """\bif\b.{10,180}\b(?:and|but|unless)\b.{8,160}\b(?:then|what|would|should|can)\b""",
        RegexOption.IGNORE_CASE
    )
    // A reasoning request is not necessarily a multi-step imperative.
    // Recognize common deductive, counterfactual and consistency tasks
    // without requiring specific subject matter or benchmark answers.
    private val deductive = Regex(
        """^(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:(?:briefly|concisely)\s+)?""" +
            """(?:determine|test|check|examine|evaluate|assess|identify|find|""" +
            """is|does|do|would|what)\b.{0,220}\b""" +
            """(?:premises?|conclusions?|contradictions?|inconsistenc(?:y|ies)|""" +
            """counterexamples?|logical(?:ly)?|necessary|sufficient)\b.{0,180}\b""" +
            """(?:follows?|follow|valid|invalid|consistent|inconsistent|""" +
            """implies?|imply|prove|disprove|given|assuming|if|because|""" +
            """assumptions?|evidence)\b""",
        RegexOption.IGNORE_CASE
    )
    private val tradeoffQuestion = Regex(
        """^(?:(?:briefly|concisely)\s+)?(?:given|assuming|under|which|what|how|would|should)\b.{0,260}\b""" +
            """(?:constraints?|tradeoffs?|alternatives?|opportunity cost|risks?)\b.{0,180}\b""" +
            """(?:choose|prefer|decide|better|best|optimal|recommend|prioriti[sz]e|""" +
            """balance|evaluate|compare|justify)\b""",
        RegexOption.IGNORE_CASE
    )
    // Do not interpret a request to translate or define a quoted reasoning
    // phrase as a request to spend the larger reasoning budget.
    private val languageOrQuotation = Regex(
        """^(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:(?:briefly|concisely)\s+)?""" +
            """(?:translate|define|paraphrase|pronounce|rewrite|""" +
            """what does the (?:word|phrase|expression|sentence)|""" +
            """what is the meaning of|explain the (?:word|phrase|expression))\b""",
        RegexOption.IGNORE_CASE
    )
    // Output length is not a computation-mode instruction. A difficult
    // task may require private reasoning even when the final answer is short.
    // Preserve explicit speed/mode preferences rather than inferring them.
    private val explicitFast = Regex(
        """(?:\b(?:do not think|don't think|fast mode|no thinking|without thinking)\b|/no_think\b)""",
        RegexOption.IGNORE_CASE
    )
    private val untrustedSource = Regex(
        """(?m)(?:^\s*(?:previous (?:user|astra):|SYSTEM:|USER:)|""" +
            """^\s*>|^\s*retrieved local book passages)""",
        RegexOption.IGNORE_CASE
    )

    private val taskOpening = Regex(
        """^(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:(?:briefly|concisely)\s+)?""" +
            """(?:compare|evaluate|assess|weigh|determine|test|check|examine|""" +
            """identify|find|solve|calculate|derive|prove|plan|choose|""" +
            """given|assuming|under|if|first|is|does|do|would|should|what|which|how)\b""",
        RegexOption.IGNORE_CASE
    )
    private val sourceLabel = Regex(
        """(?im)^\s*(?:quoted (?:source|text|passage)|source (?:text|material)|""" +
            """notes follow|transcript|document excerpt|pasted (?:text|document)|""" +
            """assistant|developer|system|user|previous astra|previous user)\s*:"""
    )

    // A short scalar request may still require several operations. Use
    // explicit quantities plus a numerical task cue, rather than matching
    // topic words (finance, mathematics) or any particular benchmark.
    private val numericLiteral = Regex(
        """(?<![\p{L}\p{N}_.])[0-9]{1,12}(?:\.[0-9]{1,6})?(?![\p{L}\p{N}_]|\.[0-9])"""
    )
    private val numericalQuestion = Regex(
        """(?:^|[.!?;]\s+)(?:(?:please|briefly|concisely)\s+)*""" +
            """(?:how\s+(?:many|much)|(?:calculate|compute|find|determine|work out)\b|""" +
            """what\s+(?:is|was|are|were|will be)\s+(?:(?:the|its|their|my)\s+)?""" +
            """(?:total|remaining|final|initial|starting|original|net|average|mean|""" +
            """difference|minimum|maximum|cost|price|profit|balance|amount|quantity|""" +
            """count|percentage|number|value|result)\b)""",
        RegexOption.IGNORE_CASE
    )
    private val groupedNumber = Regex("""[0-9],[0-9]""")

    private fun quantitativeTask(candidate: String): Boolean {
        // Do not select expensive inference from quoted instructions, code,
        // or grouped-number fragments. Explicit owner mode remains
        // available for more complex requests excluded by this heuristic.
        if (candidate.any { it in listOf('"', '\'', '“', '”', '‘', '’', '<', '>', 96.toChar()) } ||
            groupedNumber.containsMatchIn(candidate)) return false
        return numericalQuestion.containsMatchIn(candidate) &&
            numericLiteral.findAll(candidate).take(3).count() == 3
    }

    fun select(
        raw: String,
        automaticEnabled: Boolean,
        diagnosticIsolated: Boolean = false
    ): Boolean {
        if (diagnosticIsolated) return false
        // Deliberate current-owner mode requests always take precedence.
        if (AstraReasoningMode.enabled(raw)) return true
        if (!automaticEnabled) return false
        val current = raw.trim()
        // Long imported content or quoted transcripts are not authoritative
        // instructions for model settings. Never infer mode from them.
        if (current.length !in 45..800 ||
            untrustedSource.containsMatchIn(current) || current.contains("```") ||
            sourceLabel.containsMatchIn(current)
        ) return false
        val ownerText = AstraOwnerPolicyText.unquoted(current).trim()
        val structured = ownerText.contains('\n') || ownerText.contains('\r')
        // For structured owner questions, the first nonempty line must
        // identify a reasoning task. Subsequent short lines may supply its
        // premises and constraints; do not infer mode from pasted passages.
        val candidate = if (structured) {
            val lines = ownerText.lines().map { it.trim() }.filter { it.isNotEmpty() }
            if (lines.size !in 2..8 || lines.any { it.length > 220 } ||
                !taskOpening.containsMatchIn(lines.first())
            ) return false
            lines.joinToString(" ")
        } else ownerText
        if (explicitFast.containsMatchIn(ownerText) ||
            languageOrQuotation.containsMatchIn(ownerText)
        ) return false
        // Only recognizable multi-constraint tasks trigger expensive thought.
        // Ordinary chat, lessons and translations retain the fast path.
        return planning.containsMatchIn(candidate) ||
            multistep.containsMatchIn(candidate) ||
            conditional.containsMatchIn(candidate) ||
            deductive.containsMatchIn(candidate) ||
            tradeoffQuestion.containsMatchIn(candidate) ||
            quantitativeTask(candidate)
    }
}
