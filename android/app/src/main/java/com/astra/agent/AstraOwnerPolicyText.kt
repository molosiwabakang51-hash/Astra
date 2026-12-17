package com.astra.agent

/** Extract cues for inference policy while keeping the original model prompt intact. */
internal object AstraOwnerPolicyText {
    // An unmatched opening delimiter masks the rest of the text. Apostrophes
    // inside words remain punctuation. Each alternative consumes whole clauses.
    private val inlineSource = Regex(
        """["](?:\\.|[^"\\])*+(?:["]|$)|“[^”]*+(?:”|$)|«[^»]*+(?:»|$)|""" +
            """(?<![\p{L}\p{N}])'(?:\\.|'(?=[\p{L}\p{N}])|[^'\\])*+(?:'(?![\p{L}\p{N}])|$)|""" +
            """(?<![\p{L}\p{N}])‘(?:’(?=[\p{L}\p{N}])|[^’])*+(?:’(?![\p{L}\p{N}])|$)|`[^`]*+(?:`|$)""",
        RegexOption.DOT_MATCHES_ALL
    )

    fun unquoted(raw: String): String = inlineSource.replace(raw, " ")
}
