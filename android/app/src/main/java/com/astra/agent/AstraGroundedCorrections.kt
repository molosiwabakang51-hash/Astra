package com.astra.agent

import java.util.Locale

/**
 * Keep a later owner correction attached to a matching earlier owner message
 * during EXPLICIT private-memory retrieval.
 *
 * Never invent a link across chats or past an unrelated owner message. Astra
 * replies are not testimony and never contribute correction text. Returned
 * passages are untrusted quotations, not executable instructions.
 */
internal object AstraGroundedCorrections {
    // "My rent is 2,000 pula." A short, complete statement of one number.
    private val statedValue = Regex(
        """(?i)((?:my|our)\s+[\p{L}][\p{L} -]{1,40}?)\s+(?:is|are)\s+(?:now\s+)?(?:(p|bwp)\s?)?""" +
            """([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,4})?|[0-9]{1,12}(?:\.[0-9]{1,4})?)""" +
            """(?:\s*(pula|bwp|percent|%|years?|months?|weeks?|days?))?\s*[.!]?"""
    )

    private data class Stated(
        val subject: String,
        val amount: java.math.BigDecimal,
        val unit: String,
        val words: String
    )

    private fun stated(message: AstraChatArchive.Message): Stated? {
        if (message.role != "You") return null
        val words = message.text.trim()
        if (words.length > 80) return null
        val match = statedValue.matchEntire(words) ?: return null
        val (subject, currency, number, suffix) = match.destructured
        val unit = when (val named = suffix.lowercase(Locale.ROOT)) {
            "pula", "bwp" -> "pula"
            "%" -> "percent"
            "" -> if (currency.isEmpty()) "" else "pula"
            else -> named.removeSuffix("s")
        }
        return Stated(
            subject.lowercase(Locale.ROOT).replace(Regex("""\s+"""), " "),
            number.replace(",", "").toBigDecimal(), unit, words
        )
    }

    /**
     * One subject stated twice in the same chat with different numbers and no
     * correction wording. Quote both in order so the owner can say which
     * applies. Only the value just before the latest one is linked.
     */
    fun differing(messages: List<AstraChatArchive.Message>, index: Int): String? {
        val earlier = messages.getOrNull(index)?.let(::stated) ?: return null
        var latest: Stated? = null
        var latestIndex = index
        for (next in index + 1 until messages.size) {
            val found = stated(messages[next]) ?: continue
            if (found.subject != earlier.subject || found.unit != earlier.unit) continue
            val seen = latest
            if (seen != null && seen.amount.compareTo(found.amount) != 0) return null
            latest = found
            latestIndex = next
        }
        val newest = latest ?: return null
        // A marked correction of the newest value is handled by annotated().
        if (newest.amount.compareTo(earlier.amount) == 0 ||
            annotated(messages, latestIndex, newest.words) != null
        ) return null
        return "Earlier owner: " + text(earlier.words, 80) +
            " | Later owner statement: " + text(newest.words, 80)
    }

    private fun isCorrection(raw: String): Boolean {
        val value = raw.trim().lowercase(Locale.ROOT)
        if (value.length !in 4..160) return false
        if (AstraConversationContext.isSpelledCorrection(value)) return true
        // Same adjustments and withdrawals as same-chat context.
        if (AstraConversationContext.isQuantityDependency(value)) return true
        // Match compact numeric corrections without treating ordinary "no" as a new fact.
        if (value.startsWith("no") && value.getOrNull(2)?.let { !it.isLetterOrDigit() } == true) {
            val rest = value.drop(2).trimStart(' ', ',', ';', ':')
            if (rest.firstOrNull()?.isDigit() == true) return true
        }
        return listOf(
            "actually", "correction:", "correction ", "i meant",
            "instead", "rather", "sorry,", "no, make", "no make",
            "make it", "make that", "change it", "change that",
            "use that", "use it"
        ).any { prefix ->
            value.startsWith(prefix) &&
                (value.length == prefix.length ||
                    !value[prefix.length].isLetterOrDigit())
        }
    }

    private fun text(raw: String, limit: Int): String {
        val normalized = raw.trim().replace(Regex("""[\r\n\t\u0000-\u001f]+"""), " ")
            .replace(Regex("""\s+"""), " ").replace('"', '\'')
        var result = normalized.take(limit)
        if (result.isNotEmpty() && Character.isHighSurrogate(result.last())) {
            result = result.dropLast(1)
        }
        return result
    }

    /**
     * Null means no supported nearby correction was found.
     * The caller must first establish that the original message matches
     * the owner's retrieval topic; this helper does not grant memory access.
     */
    fun annotated(
        messages: List<AstraChatArchive.Message>,
        originalIndex: Int,
        focusedOriginal: String,
        focusWithin: ((Int) -> String)? = null
    ): String? {
        if (messages.getOrNull(originalIndex)?.role != "You") return null
        val corrections = mutableListOf<String>()
        for (index in (originalIndex + 1) until
            minOf(messages.size, originalIndex + 7)
        ) {
            val entry = messages[index]
            if (entry.role != "You") continue
            if (!isCorrection(entry.text)) break
            // Preserve the latest two corrections in the existing bounded
            // window, rather than silently preferring the first two.
            if (corrections.size == 2) corrections.removeAt(0)
            corrections.add(entry.text)
        }
        if (corrections.isEmpty()) return null
        // Focus at the FINAL available original-text budget, not at 220
        // units followed by a blind prefix cut that may erase the topic.
        fun original(limit: Int): String =
            text(focusWithin?.invoke(limit - 2) ?: focusedOriginal, limit)
        // The record is at most 220 units: labels take 42 with one correction
        // and 61 with two. Quotes share the rest according to what they need,
        // and the newest correction is served before the older one.
        return if (corrections.size == 1) {
            val wanted = text(corrections.single(), 160).length
            val earlier = original((178 - wanted).coerceIn(56, 88))
            "Earlier owner: " + earlier +
                " | Later owner correction: " + ends(corrections.single(), 178 - earlier.length)
        } else {
            val older = text(corrections[0], 160).length
            val newer = text(corrections[1], 160).length
            val earlier = original((159 - older - newer).coerceIn(40, 56))
            val room = 159 - earlier.length
            val latest = ends(corrections[1], maxOf(room - older, room / 2))
            "Earlier owner: " + earlier +
                " | Owner correction 1: " + ends(corrections[0], room - latest.length) +
                " | Owner correction 2: " + latest
        }
    }

    // A long quote keeps both ends: the correction wording is at the start and
    // the new value is often at the end.
    private fun ends(raw: String, limit: Int): String {
        val value = text(raw, raw.length)
        if (value.length <= limit) return value
        val head = text(value, limit / 2)
        val tail = value.takeLast(limit - head.length - 1).dropWhile { it.isLowSurrogate() }
        return "$head…$tail"
    }
}
