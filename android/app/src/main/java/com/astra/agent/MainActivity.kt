package com.astra.agent

import android.Manifest
import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.PowerManager
import android.os.Environment
import android.provider.Settings
import android.net.Uri
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.Voice
import android.widget.Toast

import androidx.activity.compose.BackHandler
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.lifecycle.lifecycleScope
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.interaction.collectIsDraggedAsState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.gestures.animateScrollBy
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.draw.alpha
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.withContext

import org.json.JSONArray
import org.json.JSONObject

import java.math.BigDecimal
import java.math.BigInteger
import java.math.MathContext
import java.security.SecureRandom
import java.text.DateFormat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs
import kotlin.math.ln
import kotlin.math.pow
import kotlin.math.sqrt

/*
============================================================
ASTRA v0.10.2 — OFFLINE AI ASSISTANT
============================================================

FRONT OFFICE
- Chat
- Tasks
- Notes
- Tools
- Settings

MIDDLE OFFICE
- Intent processing
- Mathematics
- Finance
- Utilities
- Local search
- Voice management

BACK OFFICE
- Persistent local storage
- Data migration
- Export/import
- Settings persistence

IMPORTANT:
This implementation uses Android's installed speech
services. On-device recognition is preferred, but a
separate speech model is not bundled.

Add RECORD_AUDIO permission to AndroidManifest.xml.

This version preserves the existing SharedPreferences
keys: history, notes, tasks.

============================================================
*/

// ============================================================
// CONSTANTS
// ============================================================

private val ASTRA_VERSION: String get() = BuildConfig.VERSION_NAME
private const val MAX_HISTORY = AstraConversationHistory.MAX_RETAINED_TURNS

private const val WELCOME =
    "Hello. How can I help you?"

// ============================================================
// BACK OFFICE — MODELS
// ============================================================

private data class ChatMessage(
    val role: String,
    val text: String
)

private enum class AssistantAction {
    NONE,
    NEW_CONVERSATION,
    OPEN_CONVERSATIONS,
    CLEAR_CHAT,
    COPY_CHAT,
    SHARE_CHAT,
    OPEN_CHAT,
    OPEN_STUDY,
    OPEN_TASKS,
    OPEN_NOTES,
    OPEN_TOOLS,
    OPEN_SETTINGS
}

private data class AssistantResult(
    val text: String,
    val action: AssistantAction = AssistantAction.NONE,
    val sensitive: Boolean = false
)

// ============================================================
// BACK OFFICE — STORAGE
// ============================================================

private class AstraStorage(
    context: Context
) {

    private val prefs =
        context.getSharedPreferences(
            "astra",
            Context.MODE_PRIVATE
        )

    fun loadArchivedChats(): List<AstraChatArchive.Chat> =
        AstraChatArchive.decode(getString("astra_chat_archive", "[]"))

    fun saveArchivedChats(chats: List<AstraChatArchive.Chat>) {
        setString("astra_chat_archive", AstraChatArchive.encode(chats))
    }

    fun loadHistory(): List<ChatMessage> {

        return try {

            val array = JSONArray(
                prefs.getString(
                    "history",
                    "[]"
                )
            )

            List(array.length()) { index ->

                val item =
                    array.getJSONObject(index)

                val role = item.optString("role")
                ChatMessage(
                    role,
                    AstraOfflinePolicy.recoverInterruptedMessage(
                        role, item.optString("text")
                    )
                )
            }

        } catch (_: Exception) {
            emptyList()
        }
    }

    fun loadNotes(): List<String> =
        loadStrings("notes")

    fun loadTasks(): List<String> =
        loadStrings("tasks")

    fun loadCompletedTasks(): List<String> =
        loadStrings("completed_tasks")

    private fun loadStrings(
        key: String
    ): List<String> {

        return try {

            val array = JSONArray(
                prefs.getString(
                    key,
                    "[]"
                )
            )

            List(array.length()) {
                array.getString(it)
            }

        } catch (_: Exception) {
            emptyList()
        }
    }

    fun getBoolean(
        key: String,
        default: Boolean = false
    ): Boolean {

        return prefs.getBoolean(
            key,
            default
        )
    }

    fun setBoolean(
        key: String,
        value: Boolean
    ) {

        prefs.edit()
            .putBoolean(key, value)
            .apply()
    }

    fun getString(key: String, default: String): String =
        prefs.getString(key, default) ?: default

    fun setString(key: String, value: String) {
        prefs.edit().putString(key, value).apply()
    }

    fun getInt(key: String, default: Int = 0): Int =
        prefs.getInt(key, default)

    fun setInt(key: String, value: Int) {
        prefs.edit().putInt(key, value).apply()
    }

    /**
     * Commit all workflow changes together before updating Compose UI.
     * Existing JSON and percent-encoded collection formats stay unchanged.
     */
    fun commitWorkflow(next: AstraWorkflow.Snapshot) {
        fun json(items: List<String>): String =
            JSONArray().apply { items.forEach { put(it) } }.toString()

        val saved = prefs.edit()
            .putString("tasks", json(next.tasks))
            .putString("completed_tasks", json(next.completed))
            .putString("notes", json(next.notes))
            .putString("astra_shopping_items", AstraWorkflow.encodeItems(next.shopping))
            .putString("astra_habits", AstraWorkflow.encodeItems(next.habits))
            .commit()
        check(saved) { "Could not save the workflow; nothing was applied." }
    }

    fun exportBackup(): String =
        AstraBackupCodec.encode(prefs.all)

    fun restoreBackup(payload: AstraBackupCodec.Payload) {
        val editor = prefs.edit()
        payload.values.forEach { (key, value) ->
            when (value) {
                is String -> editor.putString(key, value)
                is Boolean -> editor.putBoolean(key, value)
                is Int -> editor.putInt(key, value)
                else -> throw IllegalArgumentException("Unsupported backup setting.")
            }
        }
        if (!editor.commit()) {
            throw IllegalStateException("Could not save the restored data.")
        }
    }

    fun save(
        history: List<ChatMessage>,
        notes: List<String>,
        tasks: List<String>,
        completed: List<String>
    ) {

        val historyArray = JSONArray()

        history.takeLast(
            MAX_HISTORY
        ).forEach {

            historyArray.put(
                JSONObject()
                    .put("role", it.role)
                    .put("text", it.text)
            )
        }

        fun stringArray(
            values: List<String>
        ): JSONArray {

            val result = JSONArray()

            values.forEach {
                result.put(it)
            }

            return result
        }

        prefs.edit()
            .putString(
                "history",
                historyArray.toString()
            )
            .putString(
                "notes",
                stringArray(notes).toString()
            )
            .putString(
                "tasks",
                stringArray(tasks).toString()
            )
            .putString(
                "completed_tasks",
                stringArray(completed).toString()
            )
            .apply()
    }
}

// ============================================================
// MIDDLE OFFICE — NUMBER FORMATTING
// ============================================================

private object Numbers {

    fun format(
        value: Double
    ): String {

        if (!value.isFinite()) {
            return "Undefined"
        }

        return try {

            BigDecimal.valueOf(value)
                .stripTrailingZeros()
                .toPlainString()

        } catch (_: Exception) {

            value.toString()
        }
    }

    fun percent(
        value: Double
    ): String {

        return "${format(value)}%"
    }
}

// ============================================================
// MIDDLE OFFICE — EXACT COMBINATORICS
// ============================================================

private object Combinatorics {

    fun factorial(
        n: Int
    ): BigInteger {

        require(n >= 0)

        var result = BigInteger.ONE

        for (i in 2..n) {

            result = result.multiply(
                BigInteger.valueOf(
                    i.toLong()
                )
            )
        }

        return result
    }

    fun permutations(
        n: Int,
        r: Int
    ): BigInteger {

        require(
            n >= 0 &&
            r >= 0 &&
            r <= n
        )

        var result = BigInteger.ONE

        for (i in 0 until r) {

            result = result.multiply(
                BigInteger.valueOf(
                    (n - i).toLong()
                )
            )
        }

        return result
    }

    fun combinations(
        n: Int,
        r: Int
    ): BigInteger {

        require(
            n >= 0 &&
            r >= 0 &&
            r <= n
        )

        val k = minOf(
            r,
            n - r
        )

        var result = BigInteger.ONE

        for (i in 1..k) {

            result = result
                .multiply(
                    BigInteger.valueOf(
                        (n - k + i).toLong()
                    )
                )
                .divide(
                    BigInteger.valueOf(
                        i.toLong()
                    )
                )
        }

        return result
    }
}

// ============================================================
// MIDDLE OFFICE — EXPRESSION PARSER
// ============================================================

private class ExpressionParser(
    private val source: String
) {

    private var position = 0

    fun parse(): Double {

        val result = sum()

        skipSpaces()

        require(
            position == source.length
        )

        require(
            result.isFinite()
        )

        return result
    }

    private fun skipSpaces() {

        while (
            position < source.length &&
            source[position].isWhitespace()
        ) {

            position++
        }
    }

    private fun eat(
        character: Char
    ): Boolean {

        skipSpaces()

        if (
            position < source.length &&
            source[position] == character
        ) {

            position++
            return true
        }

        return false
    }

    private fun sum(): Double {

        var result = product()

        while (true) {

            result = when {

                eat('+') ->
                    result + product()

                eat('-') ->
                    result - product()

                else ->
                    return result
            }
        }
    }

    private fun product(): Double {

        var result = unary()

        while (true) {

            result = when {

                eat('*') ->
                    result * unary()

                eat('/') -> {

                    val divisor = unary()

                    require(
                        divisor != 0.0
                    )

                    result / divisor
                }

                else ->
                    return result
            }
        }
    }

    private fun unary(): Double {

        if (eat('+')) {
            return unary()
        }

        if (eat('-')) {
            return -unary()
        }

        return power()
    }

    private fun power(): Double {

        val base = atom()

        return if (eat('^')) {

            base.pow(unary())

        } else {

            base
        }
    }

    private fun atom(): Double {

        if (eat('(')) {

            val result = sum()

            require(eat(')'))

            return result
        }

        skipSpaces()

        val start = position

        while (
            position < source.length &&
            (
                source[position].isDigit() ||
                source[position] == '.'
            )
        ) {

            position++
        }

        require(start < position)

        return source.substring(
            start,
            position
        ).toDouble()
    }
}

// ============================================================
// MIDDLE OFFICE — MATHEMATICS
// ============================================================

private object MathEngine {

    private const val N =
        """(-?\d+(?:\.\d+)?)"""

    fun process(
        raw: String
    ): String? {

        val input = raw.trim()
            .replace(
                Regex(
                    """[?!]+$"""
                ),
                ""
            )
            .replace(
                Regex(
                    """(?i)^(?:calculate|compute|evaluate|what is|what's|how much is)\s+"""
                ),
                ""
            )
            .trim()

        val factorial = Regex(
            """(?i)^(?:factorial of\s+)?(\d+)!?$"""
        ).matchEntire(input)

        if (
            factorial != null &&
            (
                input.contains("!") ||
                input.startsWith(
                    "factorial",
                    true
                )
            )
        ) {

            val n = factorial
                .groupValues[1]
                .toIntOrNull()

            if (
                n == null ||
                n > 500
            ) {

                return "Factorial input must be between 0 and 500."
            }

            return "= ${Combinatorics.factorial(n)}"
        }

        val permutations = Regex(
            """(?i)^(?:permutations?|npr)\s*\(?\s*(\d+)\s*[, ]\s*(\d+)\s*\)?$"""
        ).matchEntire(input)

        if (permutations != null) {

            val n = permutations
                .groupValues[1]
                .toIntOrNull()

            val r = permutations
                .groupValues[2]
                .toIntOrNull()

            if (
                n == null ||
                r == null ||
                n > 500 ||
                r > n
            ) {

                return "Require 0 ≤ r ≤ n ≤ 500."
            }

            return "P($n, $r) = ${Combinatorics.permutations(n, r)}"
        }

        val combinations = Regex(
            """(?i)^(?:combinations?|ncr)\s*\(?\s*(\d+)\s*[, ]\s*(\d+)\s*\)?$"""
        ).matchEntire(input)

        if (combinations != null) {

            val n = combinations
                .groupValues[1]
                .toIntOrNull()

            val r = combinations
                .groupValues[2]
                .toIntOrNull()

            if (
                n == null ||
                r == null ||
                n > 500 ||
                r > n
            ) {

                return "Require 0 ≤ r ≤ n ≤ 500."
            }

            return "C($n, $r) = ${Combinatorics.combinations(n, r)}"
        }

        val percentOf = Regex(
            """(?i)^$N\s*(?:percent|%)\s+of\s+$N$"""
        ).matchEntire(input)

        if (percentOf != null) {

            val a = percentOf
                .groupValues[1]
                .toDouble()

            val b = percentOf
                .groupValues[2]
                .toDouble()

            return "= ${Numbers.format(a * b / 100)}"
        }

        val percentageChange = Regex(
            """(?i)^percentage change\s+from\s+$N\s+to\s+$N$"""
        ).matchEntire(input)

        if (percentageChange != null) {

            val initial = percentageChange
                .groupValues[1]
                .toDouble()

            val final = percentageChange
                .groupValues[2]
                .toDouble()

            if (initial == 0.0) {
                return "Initial value cannot be zero."
            }

            return "Percentage change: ${Numbers.percent((final - initial) / abs(initial) * 100)}"
        }

        val percentageIncrease = Regex(
            """(?i)^(?:increase|decrease)\s+$N\s+by\s+$N\s*(?:percent|%)$"""
        ).matchEntire(input)

        if (percentageIncrease != null) {

            val value = percentageIncrease
                .groupValues[1]
                .toDouble()

            val percent = percentageIncrease
                .groupValues[2]
                .toDouble()

            val increase = input.startsWith(
                "increase",
                true
            )

            val result = if (increase) {

                value * (1 + percent / 100)

            } else {

                value * (1 - percent / 100)
            }

            return "= ${Numbers.format(result)}"
        }

        val root = Regex(
            """(?i)^(?:square root|sqrt)\s+(?:of\s+)?$N$"""
        ).matchEntire(input)

        if (root != null) {

            val n = root
                .groupValues[1]
                .toDouble()

            return if (n < 0) {

                "No real square root exists."

            } else {

                "= ${Numbers.format(sqrt(n))}"
            }
        }

        val logarithm = Regex(
            """(?i)^(?:ln|natural log)\s+(?:of\s+)?$N$"""
        ).matchEntire(input)

        if (logarithm != null) {

            val n = logarithm
                .groupValues[1]
                .toDouble()

            return if (n <= 0) {

                "The logarithm requires a positive input."

            } else {

                "= ${Numbers.format(ln(n))}"
            }
        }

        val power = Regex(
            """(?i)^$N\s+(?:to the power of|raised to)\s+$N$"""
        ).matchEntire(input)

        if (power != null) {

            val a = power
                .groupValues[1]
                .toDouble()

            val b = power
                .groupValues[2]
                .toDouble()

            return "= ${Numbers.format(a.pow(b))}"
        }

        val normalized = input
            .replace(
                Regex("""(?i)\bmultiplied by\b"""),
                "*"
            )
            .replace(
                Regex("""(?i)\bdivided by\b"""),
                "/"
            )
            .replace(
                Regex("""(?i)\btimes\b"""),
                "*"
            )
            .replace(
                Regex("""(?i)\bplus\b"""),
                "+"
            )
            .replace(
                Regex("""(?i)\bminus\b"""),
                "-"
            )
            .replace("×", "*")
            .replace("÷", "/")

        if (
            !normalized.matches(
                Regex(
                    """[0-9+\-*/^().\s]+"""
                )
            ) ||
            normalized.none {
                it.isDigit()
            }
        ) {

            return null
        }

        return try {

            val result =
                ExpressionParser(
                    normalized
                ).parse()

            "= ${Numbers.format(result)}"

        } catch (_: Exception) {

            "Invalid mathematical expression."
        }
    }
}

// ============================================================
// MIDDLE OFFICE — FINANCE
// ============================================================

private object FinanceEngine {

    private const val N =
        """(-?\d+(?:\.\d+)?)"""

    fun process(
        raw: String
    ): String? {

        val input = raw.trim()

        val compound = Regex(
            """(?i)^compound interest\s+$N\s+$N\s+$N(?:\s+(\d+))?$"""
        ).matchEntire(input)

        if (compound != null) {

            val principal =
                compound.groupValues[1].toDouble()

            val annualRate =
                compound.groupValues[2].toDouble() / 100

            val years =
                compound.groupValues[3].toDouble()

            val frequency =
                compound.groupValues[4]
                    .toIntOrNull() ?: 1

            if (
                principal < 0 ||
                years < 0 ||
                frequency !in 1..365 ||
                1 + annualRate / frequency <= 0
            ) {

                return "Invalid compound interest parameters."
            }

            val future =
                principal *
                (1 + annualRate / frequency)
                    .pow(frequency * years)

            return "Future value: ${Numbers.format(future)}\nInterest: ${Numbers.format(future - principal)}"
        }

        val simple = Regex(
            """(?i)^simple interest\s+$N\s+$N\s+$N$"""
        ).matchEntire(input)

        if (simple != null) {

            val principal =
                simple.groupValues[1].toDouble()

            val rate =
                simple.groupValues[2].toDouble() / 100

            val years =
                simple.groupValues[3].toDouble()

            if (
                principal < 0 ||
                years < 0
            ) {

                return "Invalid principal or time."
            }

            val interest =
                principal * rate * years

            return "Interest: ${Numbers.format(interest)}\nFuture value: ${Numbers.format(principal + interest)}"
        }

        val presentValue = Regex(
            """(?i)^present value\s+$N\s+$N\s+$N$"""
        ).matchEntire(input)

        if (presentValue != null) {

            val future =
                presentValue.groupValues[1].toDouble()

            val rate =
                presentValue.groupValues[2].toDouble() / 100

            val years =
                presentValue.groupValues[3].toDouble()

            if (
                rate <= -1 ||
                years < 0
            ) {

                return "Invalid rate or time."
            }

            val result =
                future / (1 + rate).pow(years)

            return "Present value: ${Numbers.format(result)}"
        }

        val futureValue = Regex(
            """(?i)^future value\s+$N\s+$N\s+$N$"""
        ).matchEntire(input)

        if (futureValue != null) {

            val principal =
                futureValue.groupValues[1].toDouble()

            val rate =
                futureValue.groupValues[2].toDouble() / 100

            val years =
                futureValue.groupValues[3].toDouble()

            if (
                rate <= -1 ||
                years < 0
            ) {

                return "Invalid rate or time."
            }

            return "Future value: ${Numbers.format(principal * (1 + rate).pow(years))}"
        }

        val dividendYield = Regex(
            """(?i)^dividend yield\s+$N\s+$N$"""
        ).matchEntire(input)

        if (dividendYield != null) {

            val dividend =
                dividendYield.groupValues[1].toDouble()

            val price =
                dividendYield.groupValues[2].toDouble()

            if (price <= 0) {
                return "Price must be positive."
            }

            return "Dividend yield: ${Numbers.percent(dividend / price * 100)}"
        }

        val holdingReturn = Regex(
            """(?i)^(?:investment return|holding period return|hpr)\s+$N\s+$N(?:\s+$N)?$"""
        ).matchEntire(input)

        if (holdingReturn != null) {

            val initial =
                holdingReturn.groupValues[1].toDouble()

            val final =
                holdingReturn.groupValues[2].toDouble()

            val income =
                holdingReturn.groupValues[3]
                    .toDoubleOrNull() ?: 0.0

            if (initial <= 0) {
                return "Initial investment must be positive."
            }

            return "Holding-period return: ${Numbers.percent((final - initial + income) / initial * 100)}"
        }

        val annuity = Regex(
            """(?i)^annuity pv\s+$N\s+$N\s+(\d+)$"""
        ).matchEntire(input)

        if (annuity != null) {

            val payment =
                annuity.groupValues[1].toDouble()

            val rate =
                annuity.groupValues[2].toDouble() / 100

            val periods =
                annuity.groupValues[3].toIntOrNull()

            if (
                periods == null ||
                periods > 100000 ||
                rate <= -1
            ) {

                return "Invalid annuity parameters."
            }

            val result = if (rate == 0.0) {

                payment * periods

            } else {

                payment *
                (1 - (1 + rate).pow(-periods)) /
                rate
            }

            return "Present value of ordinary annuity: ${Numbers.format(result)}"
        }

        val weighted = Regex(
            """(?i)^weighted return\s+(.+)$"""
        ).matchEntire(input)

        if (weighted != null) {

            val entries =
                weighted.groupValues[1].split(",")

            var totalWeight = 0.0
            var weightedSum = 0.0

            for (entry in entries) {

                val values = entry.trim()
                    .split(
                        Regex("""\s+""")
                    )

                if (values.size != 2) {

                    return "Format: weighted return 40 10, 60 5"
                }

                val weight =
                    values[0].toDoubleOrNull()

                val rate =
                    values[1].toDoubleOrNull()

                if (
                    weight == null ||
                    rate == null ||
                    weight < 0
                ) {

                    return "Invalid portfolio data."
                }

                totalWeight += weight

                weightedSum += weight * rate
            }

            if (totalWeight <= 0) {
                return "Total weight must be positive."
            }

            return "Weighted return: ${Numbers.percent(weightedSum / totalWeight)}"
        }

        return null
    }
}

// ============================================================
// MIDDLE OFFICE — UTILITIES
// ============================================================

private object UtilityEngine {

    private val random =
        SecureRandom()

    fun process(
        raw: String
    ): AssistantResult? {

        val input = raw.trim()

        val lower =
            input.lowercase(Locale.ENGLISH)

        if (
            lower == "flip coin" ||
            lower == "flip a coin"
        ) {

            return AssistantResult(
                if (random.nextBoolean()) {
                    "Heads"
                } else {
                    "Tails"
                }
            )
        }

        if (
            lower == "roll dice" ||
            lower == "roll a die"
        ) {

            return AssistantResult(
                "Dice: ${random.nextInt(6) + 1}"
            )
        }

        val randomNumber = Regex(
            """(?i)^random number\s+(-?\d+)\s+(-?\d+)$"""
        ).matchEntire(input)

        if (randomNumber != null) {

            val minimum =
                randomNumber.groupValues[1].toIntOrNull()

            val maximum =
                randomNumber.groupValues[2].toIntOrNull()

            if (
                minimum == null ||
                maximum == null ||
                minimum > maximum
            ) {

                return AssistantResult(
                    "Invalid range."
                )
            }

            val range =
                maximum.toLong() -
                minimum.toLong() + 1L

            val value =
                minimum.toLong() +
                (random.nextDouble() * range).toLong()

            return AssistantResult(
                "Random number: $value"
            )
        }

        val password = Regex(
            """(?i)^(?:generate password|password)(?:\s+(\d+))?$"""
        ).matchEntire(input)

        if (password != null) {

            val length =
                password.groupValues[1]
                    .toIntOrNull() ?: 16

            if (length !in 8..128) {

                return AssistantResult(
                    "Password length must be 8–128."
                )
            }

            val alphabet =
                "ABCDEFGHIJKLMNOPQRSTUVWXYZ" +
                "abcdefghijklmnopqrstuvwxyz" +
                "0123456789" +
                "!@#%&*_-+="

            val result = buildString {

                repeat(length) {

                    append(
                        alphabet[
                            random.nextInt(
                                alphabet.length
                            )
                        ]
                    )
                }
            }

            return AssistantResult(
                result,
                sensitive = true
            )
        }

        val uppercase = Regex(
            """(?is)^uppercase\s+(.+)$"""
        ).matchEntire(input)

        if (uppercase != null) {

            return AssistantResult(
                uppercase.groupValues[1]
                    .uppercase(Locale.getDefault())
            )
        }

        val lowercase = Regex(
            """(?is)^lowercase\s+(.+)$"""
        ).matchEntire(input)

        if (lowercase != null) {

            return AssistantResult(
                lowercase.groupValues[1]
                    .lowercase(Locale.getDefault())
            )
        }

        val reverse = Regex(
            """(?is)^reverse text\s+(.+)$"""
        ).matchEntire(input)

        if (reverse != null) {

            return AssistantResult(
                reverse.groupValues[1]
                    .reversed()
            )
        }

        val count = Regex(
            """(?is)^count words\s+(.+)$"""
        ).matchEntire(input)

        if (count != null) {

            val text =
                count.groupValues[1]

            return AssistantResult(
                "Words: ${text.trim().split(Regex("""\s+""")).size}\nCharacters: ${text.length}"
            )
        }

        return null
    }
}


/**
 * Maps unambiguous everyday English to existing, offline and auditable commands.
 * Requests that merely discuss an action are left to the conversation model.
 * No model-generated text is executed as a tool or interpreted as permission.
 */
internal object AstraNaturalLanguage {
    fun canonical(raw: String): String {
        val text = raw.trim().replace(Regex("""\s+"""), " ")
        val clean = text.trimEnd('?', '!', '.').trim()
        val prefix = """(?:please\s+)?(?:can you\s+|could you\s+|would you\s+|will you\s+|i want you to\s+|i'd like you to\s+)?(?:please\s+)?"""
        fun match(action: String): MatchResult? =
            Regex("^$prefix$action$", RegexOption.IGNORE_CASE).matchEntire(clean)

        // Explicit help requests are safe, read-only questions. Check these
        // before the broad guard that blocks question-shaped write commands.
        match("""(?:what can you do|how can you help me|show me what you can do|can you help me)""")?.let {
            return "help"
        }

        // Never turn a quoted example or a question *about* a command into a write.
        if (clean.startsWith("why ", true) || clean.startsWith("how ", true) ||
            clean.startsWith("what happens", true) || clean.startsWith("explain ", true) ||
            clean.startsWith("do not ", true) || clean.startsWith("don't ", true)
        ) return raw

        match("""(?:show|list|display|tell me|let me see|show me|bring up|pull up)\s+(?:all\s+)?(?:my\s+)?(?:outstanding\s+|pending\s+)?tasks""")?.let {
            return "show tasks"
        }
        match("""(?:show|list|display|let me see|show me|bring up|pull up)\s+(?:all\s+)?(?:my\s+)?notes""")?.let {
            return "show notes"
        }
        match("""(?:show|list|display)\s+(?:my\s+)?completed tasks""")?.let {
            return "show completed tasks"
        }
        // Navigate to live destinations without creating a new chat or
        // interpreting free-form model output as an executable instruction.
        match("""(?:open|go to|take me to|switch to|navigate to|return to)\s+(?:the\s+|my\s+)?(?:chat|conversation)(?:\s+(?:screen|page|view))?""")?.let {
            return "open chat"
        }
        match("""(?:open|go to|take me to|switch to|navigate to|show|start)\s+(?:the\s+|my\s+)?(?:study|learning)(?:\s+(?:hub|screen|page|area))?""")?.let {
            return "open study"
        }
        match("""(?:open|go to|take me to|switch to|navigate to)\s+(?:the\s+|my\s+)?(?:settings|preferences)""")?.let {
            return "open settings"
        }
        match("""(?:open|go to|take me to|switch to|navigate to)\s+(?:the\s+|my\s+)?tasks(?: screen| page)?""")?.let {
            return "open tasks"
        }
        match("""(?:open|go to|take me to|switch to|navigate to)\s+(?:the\s+|my\s+)?notes(?: screen| page)?""")?.let {
            return "open notes"
        }
        match("""(?:open|go to|take me to|switch to|navigate to)\s+(?:the\s+)?tools(?: screen| page)?""")?.let {
            return "open tools"
        }
        match("""(?:show|open|go to|take me to)\s+(?:my\s+)?(?:previous\s+)?conversations""")?.let {
            return "open conversations"
        }
        match("""(?:show|open|go to|take me to|switch to)\s+(?:my\s+)?(?:old chats|past chats|chat history)""")?.let {
            return "open conversations"
        }
        // Specific, explicit writes only. The original command processor
        // retains its own validation and persistence semantics.
        match("""(?:add|create|make)\s+(?:a\s+|new\s+)?task\s+(?:to\s+|for\s+|called\s+)?(.+)""")?.let {
            return "add task " + it.groupValues[1]
        }
        // Adding an item to a named list is an explicit task-write request,
        // unlike a general statement such as "I need to study tonight".
        match("""(?:add|put|place)\s+(.+?)\s+(?:to|on|onto)\s+(?:my\s+|the\s+)?(?:tasks|task list|to-do list|todo list)""")?.let {
            return "add task " + it.groupValues[1].trim()
        }
        match("""(?:please\s+)?(?:remember|make a note of|write down|save a note that)\s+(?:that\s+)?(.+)""")?.let {
            return "remember that " + it.groupValues[1]
        }
        match("""(?:jot down|note down|write this down)\s*[:\-]?\s*(.+)""")?.let {
            return "remember that " + it.groupValues[1]
        }
        match("""(?:mark|set)\s+task\s+(\d+)\s+(?:as\s+)?(?:done|complete|completed)""")?.let {
            return "done " + it.groupValues[1]
        }
        match("""(?:finish|complete)\s+task\s+(\d+)""")?.let {
            return "done " + it.groupValues[1]
        }
        return raw
    }
}

// ============================================================
// MIDDLE OFFICE — COMMAND PROCESSOR
// ============================================================

private class AstraProcessor(
    private val russianTutor: RussianTutor,
    private val multilingualTutor: AstraMultilingualTutor,
    private val financeCourse: AstraFinanceCourse,
    private val mathCourse: AstraMathCourse,
    private val englishCourse: AstraEnglishCourse,
    private val tradingCourse: AstraTradingCourse,
    private val masterclass: AstraMasterclass,
    private val everydayAssistant: EverydayAssistant,
    private val dialogue: AstraDialogue
) {

    fun process(
        raw: String,
        notes: MutableList<String>,
        tasks: MutableList<String>,
        completed: MutableList<String>
    ): AssistantResult {

        val clean = AstraInput.normalize(AstraNaturalLanguage.canonical(raw))
            .trimEnd('?', '!')
            .replace(
                Regex("""\s+"""),
                " "
            )

        val lower =
            clean.lowercase(Locale.ENGLISH)

        // Direct distress disclosures receive bounded on-device support
        // ahead of generic dialogue, pending task prompts and the local LLM.
        // Do not assert that an extraordinary environmental claim is true.
        AstraDistressSupport.respond(clean)?.let { support ->
            dialogue.dismissIncompletePrompt()
            return AssistantResult(support)
        }

        AstraConversationCommands.classify(lower)?.let { command ->
            return AssistantResult(
                "",
                when (command) {
                    AstraConversationCommands.Action.NEW_CONVERSATION ->
                        AssistantAction.NEW_CONVERSATION
                    AstraConversationCommands.Action.OPEN_CONVERSATIONS ->
                        AssistantAction.OPEN_CONVERSATIONS
                    AstraConversationCommands.Action.CLEAR_CURRENT ->
                        AssistantAction.CLEAR_CHAT
                }
            )
        }

        when (lower) {

            "copy chat",
            "copy conversation" -> {

                return AssistantResult(
                    "",
                    AssistantAction.COPY_CHAT
                )
            }

            "share chat",
            "export chat" -> {

                return AssistantResult(
                    "",
                    AssistantAction.SHARE_CHAT
                )
            }

            "open chat" -> {
                return AssistantResult("", AssistantAction.OPEN_CHAT)
            }

            "open study" -> {
                return AssistantResult("", AssistantAction.OPEN_STUDY)
            }

            "open tasks" -> {

                return AssistantResult(
                    "",
                    AssistantAction.OPEN_TASKS
                )
            }

            "open notes" -> {

                return AssistantResult(
                    "",
                    AssistantAction.OPEN_NOTES
                )
            }

            "open tools" -> {

                return AssistantResult(
                    "",
                    AssistantAction.OPEN_TOOLS
                )
            }

            "open settings" -> {

                return AssistantResult(
                    "",
                    AssistantAction.OPEN_SETTINGS
                )
            }
        }

        if (
            lower in listOf(
                "hi",
                "hello",
                "hey",
                "hello astra",
                "hi astra",
                "hey astra",
                "good morning",
                "good afternoon",
                "good evening"
            )
        ) {

            return AssistantResult(
                "Hello. What would you like me to do?"
            )
        }

        // An explicit lesson, quiz or study answer takes precedence over a
        // pending task/note prompt: never save a study answer as a task.
        financeCourse.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        mathCourse.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        englishCourse.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        tradingCourse.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        masterclass.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        AstraSubjectAtlas.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        multilingualTutor.respond(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        // Explicit arithmetic questions are read-only, even if a previous
        // task or note prompt is waiting for a response. Never store them as
        // a pending task answer or ask the model to invent a numeric result.
        AstraVerifiedArithmetic.answer(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        // Read-only exact arithmetic with precedence, parentheses and
        // bounded multi-operation expressions. Never treat untrusted
        // text, a task instruction or model-generated content as math.
        AstraVerifiedExpression.answer(clean)?.let {
            dialogue.dismissIncompletePrompt()
            return AssistantResult(it)
        }
        dialogue.respond(clean, tasks, notes, completed)?.let {
            return AssistantResult(it)
        }

        AstraRecall.respond(clean, notes, tasks)?.let {
            return AssistantResult(it)
        }

        russianTutor.respond(clean)?.let {
            return AssistantResult(it)
        }

        everydayAssistant.respond(clean, tasks)?.let {
            return AssistantResult(it)
        }

        if (
            lower in listOf(
                "time",
                "current time",
                "what time is it",
                "what's the time",
                "tell me the time"
            )
        ) {

            return AssistantResult(
                DateFormat.getTimeInstance(
                    DateFormat.SHORT
                ).format(Date())
            )
        }

        if (
            lower in listOf(
                "date",
                "today",
                "today's date",
                "what is the date",
                "what day is it"
            )
        ) {

            return AssistantResult(
                SimpleDateFormat(
                    "EEEE, d MMMM yyyy",
                    Locale.getDefault()
                ).format(Date())
            )
        }

        val addTask = Regex(
            """(?i)^(?:add task|add a task|create task|task|remind me to)\s+(.+)$"""
        ).matchEntire(clean)

        if (addTask != null) {

            val task =
                addTask.groupValues[1].trim()

            tasks.add(task)

            return AssistantResult(
                "Task added: $task"
            )
        }

        val done = Regex(
            """(?i)^(?:done|complete task|finish task)\s+(\d+)$"""
        ).matchEntire(clean)

        if (done != null) {

            val index = done
                .groupValues[1]
                .toIntOrNull()
                ?.minus(1)

            if (
                index != null &&
                index in tasks.indices
            ) {

                val task =
                    tasks.removeAt(index)

                completed.add(task)

                return AssistantResult(
                    "Completed: $task"
                )
            }

            return AssistantResult(
                "Task not found."
            )
        }

        if (
            lower in listOf(
                "tasks",
                "show tasks",
                "show my tasks"
            )
        ) {

            return AssistantResult(
                if (tasks.isEmpty()) {

                    "No outstanding tasks."

                } else {

                    tasks.mapIndexed { index, task ->
                        "${index + 1}. $task"
                    }.joinToString("\n")
                }
            )
        }

        if (
            lower in listOf(
                "completed tasks",
                "show completed tasks"
            )
        ) {

            return AssistantResult(
                if (completed.isEmpty()) {

                    "No completed tasks."

                } else {

                    completed.mapIndexed { index, task ->
                        "${index + 1}. $task"
                    }.joinToString("\n")
                }
            )
        }

        val note = Regex(
            """(?i)^(?:remember that|remember|note|save note)\s+(.+)$"""
        ).matchEntire(clean)

        if (note != null) {

            notes.add(
                note.groupValues[1].trim()
            )

            return AssistantResult(
                "Note saved."
            )
        }

        if (
            lower in listOf(
                "notes",
                "show notes",
                "show my notes"
            )
        ) {

            return AssistantResult(
                if (notes.isEmpty()) {

                    "No saved notes."

                } else {

                    notes.mapIndexed { index, item ->
                        "${index + 1}. $item"
                    }.joinToString("\n")
                }
            )
        }

        val search = Regex(
            """(?i)^(?:search|find)\s+(notes|tasks)\s+(?:for\s+)?(.+)$"""
        ).matchEntire(clean)

        if (search != null) {

            val source =
                if (
                    search.groupValues[1].equals(
                        "notes",
                        true
                    )
                ) {
                    notes
                } else {
                    tasks
                }

            val query =
                search.groupValues[2]

            val results =
                source.mapIndexedNotNull { index, item ->

                    if (
                        item.contains(
                            query,
                            true
                        )
                    ) {

                        "${index + 1}. $item"

                    } else {

                        null
                    }
                }

            return AssistantResult(
                if (results.isEmpty()) {

                    "No matches found."

                } else {

                    results.joinToString("\n")
                }
            )
        }

        // Numeric projections are deterministic; never ask Qwen3 to
        // hallucinate an investment calculation.
        AstraNaturalFinance.respond(clean)?.let {
            return AssistantResult(it)
        }

        // Common educational finance questions receive a reliable offline
        // explanation even if Qwen3 weights have not yet been installed.
        AstraFinanceEducation.respond(clean)?.let {
            return AssistantResult(it)
        }

        BondAnalytics.respond(clean)?.let {
            return AssistantResult(it)
        }

        FinanceEngine.process(clean)?.let {

            return AssistantResult(it)
        }

        UtilityEngine.process(clean)?.let {

            return it
        }

        MathEngine.process(clean)?.let {

            return AssistantResult(it)
        }

        if (lower == "help" || lower == "what can you do") {
            return AssistantResult(AstraHelp.concise())
        }

        if (lower == "commands") {

            return AssistantResult(
                """
                OFFLINE AI
                Ask any normal question in chat.
                ask ai explain bond convexity
                AI runs on your phone without a model server.
                Tap Stop while Astra generates a response.

                LOCAL MEMORY
                memory overview
                recall bond duration
                what did I say about dividends
                find my notes about risk
                ask my memory why did I choose bonds?
                analyse my notes about portfolio risk
                Tap Astra icon → Search all local memory → Ask with evidence.
                Grounded AI answers include the original source excerpts.

                MISSION CONTROL
                mission control
                what should I do next
                make it high
                mark it done (requires confirmation)
                set task 1 priority high
                set task 2 priority medium
                show my progress

                FOLLOW-UP CONVERSATION
                add task (Astra asks what to add)
                remember (Astra asks for the note)
                cancel (stops a pending action)

                TASKS
                add task study finance
                show tasks
                done 1
                show completed tasks

                NOTES
                remember that bonds have duration risk
                show notes
                search notes for bonds

                MATHEMATICS
                calculate 12 * 5
                20 percent of 500
                increase 500 by 15%
                percentage change from 100 to 125
                square root of 81
                permutations 5 3
                combinations 5 3

                NATURAL FINANCIAL CALCULATIONS (offline)
                What will P50,000 grow to at 10% over 7 years?
                Calculate compound interest on P10,000 at 10% for 2 years compounded monthly
                How much should I invest today to reach P100,000 at 10% in 7 years?
                How long to double P10,000 at 10% compounded monthly?
                No extra deposits, fees or taxes are assumed.

                FINANCE EXPLANATIONS (always offline)
                explain compound interest
                what is yield to maturity
                explain bond duration
                explain convexity
                what is dividend yield
                explain portfolio diversification

                FINANCE
                bond analyze 1000 5 6 10 2
                Bond inputs: face, annual coupon %, YTM %, years, frequency
                Output: price, duration, convexity, DV01
                simple interest 10000 10 2
                compound interest 10000 10 2 12
                present value 10000 10 5
                future value 10000 10 5
                annuity pv 1000 5 10
                dividend yield 5 100
                investment return 100 120 5
                weighted return 40 10, 60 5

                DAILY LIFE
                plan my day
                add milk to shopping list
                shopping list
                remove milk from shopping list
                add habit exercise
                habit done exercise
                habits
                breathing exercise
                help me focus

                ONLINE REFERENCE (internet required)
                research the solar system
                search wikipedia for Botswana
                wikipedia bond duration
                Research queries are sent to Wikipedia.
                Astra does not send your private notes or tasks.

                UNIT CONVERSIONS
                convert 5 km to miles
                convert 100 c to f
                convert 75 kg to lb
                convert 2 hours to minutes

                LANGUAGES (entirely offline)
                languages
                learn setswana
                setswana quiz
                learn french
                learn spanish
                learn portuguese
                learn german
                learn swahili
                learn japanese
                learn mandarin
                next language lesson
                language progress
                Russian lesson 2
                Russian quiz
                Russian progress
                answer thank you

                UTILITIES
                flip coin
                roll dice
                random number 1 100
                generate password 20
                uppercase hello
                lowercase HELLO
                reverse text hello
                count words this is a test

                SYSTEM
                copy chat
                share chat
                clear chat
                open tools
                open settings
                """.trimIndent()
            )
        }

        return AssistantResult(
            "I cannot answer that reliably with Astra's current offline tools. " +
                "I can help with tasks, notes, shopping lists, daily habits, unit conversions, " +
                "Russian and multilingual practice, mathematics, and finance. " +
                "Type 'languages' for courses or 'help' for examples. " +
                "General open-ended questions are handled by the bundled offline language model."
        )
    }
}

// ============================================================
// FRONT OFFICE — MESSAGE BUBBLE
// ============================================================

@OptIn(
    ExperimentalFoundationApi::class
)
@Composable
private fun MessageBubble(
    message: ChatMessage,
    onLongPress: () -> Unit
) {

    val isUser =
        message.role == "You"
    // Render only assistant markup. Keep raw message text intact for
    // persistence, clipboard/share and local text-to-speech.
    val renderedMessage = remember(message.text, isUser) {
        if (isUser) androidx.compose.ui.text.AnnotatedString(message.text)
        else AstraMessageMarkup.render(message.text)
    }

    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement =
            if (isUser) {
                Arrangement.End
            } else {
                Arrangement.Start
            }
    ) {

        Surface(
            color = if (isUser) MaterialTheme.colorScheme.primaryContainer
                else AstraAurora.surface,
            shape = RoundedCornerShape(if (isUser) 22.dp else 18.dp),
            border = androidx.compose.foundation.BorderStroke(
                1.dp, (if (isUser) AstraAurora.violet else AstraAurora.cyan)
                    .copy(alpha = if (isUser) 0.25f else 0.17f)
            ),
            modifier = Modifier
                .fillMaxWidth(if (isUser) 0.86f else 0.96f)
                .combinedClickable(
                    onClick = {},
                    onLongClick = onLongPress
                )
        ) {

            Column(
                modifier = Modifier.padding(14.dp)
            ) {

                Text(
                    message.role,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary
                )

                Spacer(
                    Modifier.height(5.dp)
                )

                Text(
                    renderedMessage,
                    style = MaterialTheme.typography.bodyLarge
                )
            }
        }
    }
}

// ============================================================
// FRONT OFFICE — MAIN ACTIVITY
// ============================================================

class MainActivity :
    ComponentActivity(),
    TextToSpeech.OnInitListener {

    private var tts: TextToSpeech? = null

    private var recognizer: SpeechRecognizer? = null
    private val speechSession = AstraSpeechSession()
    private var speechForeground = false
    private var screenOffReceiverRegistered = false

    // Hardware screen-off may precede Activity onPause/onStop. Cancel both
    // dictation and speech immediately, even with app lock disabled.
    private val screenOffReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action == Intent.ACTION_SCREEN_OFF) {
                speechForeground = false
                speechSession.cancel()
                recognizer?.cancel()
                listening = false
                tts?.stop()
            }
        }
    }

    private var ttsReady by mutableStateOf(false)

    private var offlineVoiceAvailable by mutableStateOf(false)

    private var offlineVoiceName by mutableStateOf("")

    private var listening by mutableStateOf(false)

    private var secureLockEnabled by mutableStateOf(false)
    private var workspaceUnlocked by mutableStateOf(true)
    private var backgroundLockDelayMillis by mutableLongStateOf(0L)
    private var idleTimeoutMillis by mutableLongStateOf(0L)
    private var lastUserInteractionElapsedMs: Long = 0L
    private val idleLockHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private val idleLockRunnable = Runnable { checkForegroundIdleTimeout() }
    private var backgroundedAtElapsedMs: Long? = null
    private var backgroundSessionWasUnlocked = false
    private var authenticationInProgress = false

    // The model-picker callback MUST survive chat UI disposal, activity
    // backgrounding and the opt-in biometric lock while Files is open.
    // Compose-scoped launchers/coroutines can disappear during this flow.
    private var modelImportRunning by mutableStateOf(false)
    private var modelImportStatus by mutableStateOf("")
    private var modelSetupRequested by mutableStateOf(false)

    private fun updateModelImportStatus(message: String, stage: String) {
        modelImportStatus = message
        // Persist only sanitized, non-file-specific diagnostics: no URIs,
        // paths, private filenames, model prompts or read permissions.
        getSharedPreferences("astra", Context.MODE_PRIVATE).edit()
            .putString("astra_model_import_status", message.take(350))
            .putString("astra_model_import_stage", stage)
            .apply()
    }

    private val importModelLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { selected ->
        // The Files callback can be delivered after an Activity recreation.
        // Only the app-process coordinator owns the large copy and its SAF grant.
        modelSetupRequested = true
        if (selected == null) {
            updateModelImportStatus(
                "No model selected. Choose the downloaded Qwen3 1.7B GGUF again.",
                "cancelled"
            )
        } else {
            // A stale Activity result cannot start a second 1.28 GB import.
            // Always read the coordinator's most recent state: an invalid or
            // tiny file may already have failed by the time this callback ends.
            val started = AstraModelImportCoordinator.start(applicationContext, selected)
            val snapshot = AstraModelImportCoordinator.snapshots.value
            modelImportRunning = snapshot.running
            modelImportStatus = if (started) snapshot.message else
                "A model import is already active. " + snapshot.message
        }
    }

    private fun selectOfflineModelFromFiles() {
        modelSetupRequested = true
        updateModelImportStatus(
            "Choose the downloaded Qwen3-1.7B-Q4_K_M.gguf from Files.",
            "selecting"
        )
        try {
            importModelLauncher.launch(arrayOf("*/*"))
        } catch (failure: Exception) {
            // Do not persist arbitrary provider exception text: it may
            // contain private local paths or document URIs.
            updateModelImportStatus(
                "MODEL IMPORT FAILED: Android could not open Files. " +
                    "Try again from Settings.", "failed"
            )
        }
    }

    /** Only activity foreground interactions renew the idle timeout. */
    private fun resetForegroundIdleTimer() {
        idleLockHandler.removeCallbacks(idleLockRunnable)
        lastUserInteractionElapsedMs = android.os.SystemClock.elapsedRealtime()
        if (secureLockEnabled && workspaceUnlocked && idleTimeoutMillis > 0L) {
            idleLockHandler.postDelayed(idleLockRunnable, idleTimeoutMillis)
        }
    }

    private fun lockPrivateWorkspace() {
        idleLockHandler.removeCallbacks(idleLockRunnable)
        // Never leave speech or a microphone session active behind the lock.
        speechSession.cancel()
        recognizer?.cancel()
        listening = false
        tts?.stop()
        workspaceUnlocked = false
    }

    private fun checkForegroundIdleTimeout() {
        if (!secureLockEnabled || !workspaceUnlocked || idleTimeoutMillis == 0L) return
        val elapsed = android.os.SystemClock.elapsedRealtime() - lastUserInteractionElapsedMs
        if (AstraAppLockPolicy.shouldLockForInactivity(true, idleTimeoutMillis, elapsed)) {
            lockPrivateWorkspace()
        } else {
            // If a monotonic clock check was early, re-arm only for the remainder.
            idleLockHandler.postDelayed(
                idleLockRunnable,
                (idleTimeoutMillis - elapsed).coerceAtLeast(1L)
            )
        }
    }

    override fun onUserInteraction() {
        super.onUserInteraction()
        if (secureLockEnabled && workspaceUnlocked) resetForegroundIdleTimer()
    }

    private fun requestWorkspaceAuthentication(onAccepted: () -> Unit = {
        workspaceUnlocked = true
    }) {
        if (authenticationInProgress) return
        authenticationInProgress = true
        AstraAppLock.authenticate(
            this,
            onSuccess = {
                authenticationInProgress = false
                onAccepted()
                resetForegroundIdleTimer()
            },
            onUnavailable = {
                authenticationInProgress = false
                Toast.makeText(
                    this,
                    "Authentication cancelled or unavailable. Use Android's secure screen lock.",
                    Toast.LENGTH_LONG
                ).show()
            }
        )
    }

    private var recognitionStatus by mutableStateOf(
        "Not initialized"
    )

    private var recognitionAvailable by mutableStateOf(false)

    private var pendingVoiceStart:
        (() -> Unit)? = null

    override fun onInit(
        status: Int
    ) {

        ttsReady =
            status == TextToSpeech.SUCCESS

        if (ttsReady) {

            selectOfflineVoice()
        }
    }

    private fun selectedSpeechLanguage(): SpeechLanguage =
        SpeechLanguage.fromTag(
            getSharedPreferences("astra", Context.MODE_PRIVATE)
                .getString("speech_language", "en-US")
        )

    /**
     * Android setLanguage(Locale) may silently choose a nearby regional accent.
     * Select a concrete installed voice and verify the result instead.
     */
    private fun matchingSpeechVoice(
        language: SpeechLanguage,
        offlineOnly: Boolean
    ): Voice? {
        val available = tts?.voices.orEmpty()
        val candidates = available.map { voice ->
            AstraVoiceAccentPolicy.Candidate(
                name = voice.name,
                localeTag = voice.locale.toLanguageTag(),
                networkRequired = voice.isNetworkConnectionRequired,
                installed = voice.features?.contains(
                    TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED
                ) != true,
                quality = voice.quality
            )
        }
        val match = AstraVoiceAccentPolicy.choose(
            language.tag, candidates, offlineOnly
        ) ?: return null
        return available.firstOrNull {
            it.name == match.name &&
                AstraVoiceAccentPolicy.sameAccent(
                    language.tag, it.locale.toLanguageTag()
                )
        }
    }

    private fun confirmedSpeechVoice(
        language: SpeechLanguage,
        offlineOnly: Boolean
    ): Boolean {
        val active = tts?.voice ?: return false
        return AstraVoiceAccentPolicy.sameAccent(
            language.tag, active.locale.toLanguageTag()
        ) && (!offlineOnly || !active.isNetworkConnectionRequired) &&
            active.features?.contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED) != true
    }

    private fun selectOfflineVoice() {
        val selected = selectedSpeechLanguage()
        offlineVoiceAvailable = false
        offlineVoiceName = ""
        if (!ttsReady) return
        try {
            val voice = matchingSpeechVoice(selected, offlineOnly = true)
            if (voice != null &&
                tts?.setVoice(voice) == TextToSpeech.SUCCESS &&
                confirmedSpeechVoice(selected, offlineOnly = true)
            ) {
                offlineVoiceAvailable = true
                offlineVoiceName = voice.name + " · " + voice.locale.toLanguageTag()
            }
        } catch (_: Exception) {
            offlineVoiceAvailable = false
            offlineVoiceName = ""
        }
    }

    private fun canPlaySpeechNow(): Boolean {
        val displayInteractive = (getSystemService(Context.POWER_SERVICE)
            as? PowerManager)?.isInteractive == true
        val deviceUnlocked = (getSystemService(Context.KEYGUARD_SERVICE)
            as? KeyguardManager)?.isKeyguardLocked == false
        return AstraSpeechPrivacy.mayUseVoice(
            speechForeground, secureLockEnabled, workspaceUnlocked,
            displayInteractive = displayInteractive,
            deviceUnlocked = deviceUnlocked,
            windowFocused = hasWindowFocus()
        )
    }

    private fun speak(
        text: String,
        offlineOnly: Boolean,
        previewLanguage: SpeechLanguage? = null
    ) {
        // Background/biometric/system-lock transitions may happen while the
        // local model is producing a reply. Never start playback while a
        // device keyguard, dark display or unfocused window is present.
        if (!ttsReady || !canPlaySpeechNow()) return
        val savedLanguage = getSharedPreferences("astra", Context.MODE_PRIVATE)
            .getString("astra_ai_reply_language", "auto")
        val preferred = AstraReplyLanguage.fromId(savedLanguage)
        // Fixed bilingual course cards contain English explanations alongside
        // the language being taught. Pronounce only the authored target-language
        // examples with an accent-matched installed voice; leave English glosses
        // visible in chat instead of mispronouncing the lesson aloud.
        val lessonSpeech = AstraLessonSpeech.fromLesson(
            text, selectedSpeechLanguage()
        )
        val selected = AstraVoiceAccentPolicy.forPlayback(
            selectedSpeechLanguage(), preferred, text,
            lessonLanguage = lessonSpeech?.language,
            previewLanguage = previewLanguage
        )
        val speechText = lessonSpeech?.spokenText ?: text
        val match = try {
            matchingSpeechVoice(selected, offlineOnly)
        } catch (_: Exception) {
            null
        }
        if (match == null) {
            Toast.makeText(
                this,
                "No installed " + selected.displayName +
                    (if (offlineOnly) " offline" else "") +
                    " voice matches this language and regional accent. " +
                    "Install the matching Android speech pack or choose another accent.",
                Toast.LENGTH_LONG
            ).show()
            return
        }
        val accepted = try {
            tts?.setVoice(match) == TextToSpeech.SUCCESS &&
                confirmedSpeechVoice(selected, offlineOnly)
        } catch (_: Exception) {
            false
        }
        if (!accepted) {
            Toast.makeText(
                this,
                "The speech engine could not select the requested " +
                    selected.displayName + " accent. Speech was not played.",
                Toast.LENGTH_LONG
            ).show()
            return
        }
        // Screen/keyguard state may change during TTS voice initialization.
        // Fail closed before even the first queued private utterance.
        if (!canPlaySpeechNow()) {
            tts?.stop()
            return
        }
        // A long detailed lesson may exceed Android's maximum per-utterance
        // limit. First segment replaces previous audio; remaining segments
        // queue in order. The existing lock/onStop handlers stop the entire
        // queue rather than allowing private speech in the background.
        val speechPlan = AstraSpeechChunks.partition(
            speechText,
            maxChars = (TextToSpeech.getMaxSpeechInputLength() - 200)
                .coerceIn(256, 3_000)
        )
        val utteranceId = "astra-" + android.os.SystemClock.uptimeMillis()
        var speechFailed = false
        for ((index, segment) in speechPlan.utterances.withIndex()) {
            val mode = if (index == 0) TextToSpeech.QUEUE_FLUSH
                else TextToSpeech.QUEUE_ADD
            if (tts?.speak(segment, mode, null, utteranceId + "-" + index) !=
                TextToSpeech.SUCCESS
            ) {
                speechFailed = true
                break
            }
        }
        if (speechFailed) {
            tts?.stop()
            Toast.makeText(
                this,
                "Speech playback failed. Your complete response remains in chat.",
                Toast.LENGTH_LONG
            ).show()
        } else if (speechPlan.truncated) {
            Toast.makeText(
                this,
                "Spoken playback was limited for safety. The full response remains in chat.",
                Toast.LENGTH_LONG
            ).show()
        }
    }

    private fun initializeRecognizer() {

        speechSession.cancel()
        recognizer?.cancel()
        recognizer?.destroy()

        recognizer = null

        listening = false

        try {

            if (
                Build.VERSION.SDK_INT >=
                Build.VERSION_CODES.S &&
                SpeechRecognizer.isOnDeviceRecognitionAvailable(this)
            ) {

                recognizer =
                    SpeechRecognizer.createOnDeviceSpeechRecognizer(
                        this
                    )

                recognitionAvailable = true

                recognitionStatus =
                    "On-device speech service installed (language support not verified)"

            } else {

                recognitionAvailable = false

                recognitionStatus =
                    "On-device recognition unavailable"
            }

        } catch (_: Exception) {

            recognitionAvailable = false

            recognitionStatus =
                "Recognition initialization failed"
        }
    }

    private fun startRecognition(
        onResult: (String) -> Unit,
        onError: (String) -> Unit,
        languageTag: String,
        onLanguageUnsupported: (() -> Unit)? = null
    ) {

        if (!AstraSpeechPrivacy.mayUseVoice(
                speechForeground, secureLockEnabled, workspaceUnlocked
            )
        ) {
            onError("Unlock and open Astra before using the microphone.")
            return
        }

        val engine =
            recognizer ?: run {

                onError(
                    "Local recognition unavailable."
                )

                return
            }

        // A second microphone tap is a cancellation, not a request to
        // transcribe and auto-send what the owner just cancelled.
        // Android may still deliver callbacks from the cancelled request.
        if (speechSession.isPending() || listening) {
            speechSession.cancel()
            engine.cancel()
            listening = false
            return
        }

        val requestId = speechSession.begin()
        // Keep the callback name distinct from RecognitionListener.onError(Int).
        val reportError = onError
        try {
        engine.setRecognitionListener(
            object : RecognitionListener {

                override fun onReadyForSpeech(
                    params: Bundle?
                ) {

                    if (speechSession.accepts(requestId)) listening = true
                }

                override fun onBeginningOfSpeech() {}

                override fun onRmsChanged(
                    rmsdB: Float
                ) {}

                override fun onBufferReceived(
                    buffer: ByteArray?
                ) {}

                override fun onEndOfSpeech() {

                    if (speechSession.accepts(requestId)) listening = false
                }

                override fun onError(
                    error: Int
                ) {
                    // Ignore a service callback from a cancelled, replaced,
                    // or background-locked recognition request.
                    if (!speechSession.complete(requestId)) return
                    listening = false

                    if (
                        (error == SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED ||
                         error == SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE) &&
                        onLanguageUnsupported != null
                    ) {
                        onLanguageUnsupported()
                        return
                    }

                    reportError(
                        when (error) {

                            SpeechRecognizer.ERROR_NO_MATCH ->
                                "No speech recognized."

                            SpeechRecognizer.ERROR_SPEECH_TIMEOUT ->
                                "No speech detected."

                            SpeechRecognizer.ERROR_AUDIO ->
                                "Microphone error."

                            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ->
                                "Microphone permission required."

                            SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED ->
                                "Speech recognition does not support the selected language. Check installed recognition languages in Android settings."

                            SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE ->
                                "Speech recognition language is not available on this device. Install its offline language pack or select another language."

                            SpeechRecognizer.ERROR_NETWORK ->
                                "Speech service requested a network connection. Offline recognition may not be installed."

                            SpeechRecognizer.ERROR_RECOGNIZER_BUSY ->
                                "Speech recognition is busy. Stop listening and try again."

                            SpeechRecognizer.ERROR_CLIENT ->
                                "Speech recognition could not start. Close and reopen the microphone, then try again."

                            else ->
                                "Speech recognition failed (code $error). Check the device speech service and microphone settings."
                        }
                    )
                }

                override fun onResults(
                    results: Bundle?
                ) {
                    // A late final result must never restart a cancelled
                    // dictation, submit text, or reveal it after a lock.
                    if (!speechSession.complete(requestId)) return
                    listening = false

                    val text = results
                        ?.getStringArrayList(
                            SpeechRecognizer.RESULTS_RECOGNITION
                        )
                        ?.firstOrNull()

                    if (!text.isNullOrBlank()) {

                        onResult(text)

                    } else {

                        reportError("No speech recognized.")
                    }
                }

                override fun onPartialResults(
                    partialResults: Bundle?
                ) {}

                override fun onEvent(
                    eventType: Int,
                    params: Bundle?
                ) {}
            }
        )
        } catch (_: Exception) {
            speechSession.complete(requestId)
            listening = false
            reportError("Unable to initialize the device speech service.")
            return
        }

        val intent = Intent(
            RecognizerIntent.ACTION_RECOGNIZE_SPEECH
        ).apply {

            putExtra(
                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
            )

            putExtra(
                RecognizerIntent.EXTRA_PREFER_OFFLINE,
                true
            )

            putExtra(
                RecognizerIntent.EXTRA_LANGUAGE,
                languageTag
            )
        }

        try {

            listening = true

            engine.startListening(intent)

        } catch (_: Exception) {

            speechSession.complete(requestId)
            listening = false

            onError(
                "Unable to start recognition."
            )
        }
    }

    override fun onCreate(
        savedInstanceState: Bundle?
    ) {

        super.onCreate(savedInstanceState)
        val modelPrefs = getSharedPreferences("astra", Context.MODE_PRIVATE)
        val previousStage = modelPrefs.getString("astra_model_import_stage", "idle")
        val activeImport = AstraModelImportCoordinator.isRunning()
        modelImportRunning = activeImport
        modelImportStatus = if (activeImport) {
            AstraModelImportCoordinator.snapshots.value.message
        } else if (previousStage == "copying" || previousStage == "selecting") {
            "Previous 1.7B import stopped when Android ended the app process. " +
                "Select the same downloaded GGUF again; the original file is intact."
        } else {
            modelPrefs.getString("astra_model_import_status", "").orEmpty()
        }
        modelSetupRequested = activeImport ||
            previousStage in setOf("copying", "selecting")
        if (!activeImport && modelSetupRequested) {
            updateModelImportStatus(modelImportStatus, "interrupted")
        }
        // Observe progress from the process-wide import rather than tying the
        // 1.28 GB copy to this Activity's lifecycle. A recreated Activity can
        // immediately show the same import stage without restarting its copy.
        lifecycleScope.launch {
            AstraModelImportCoordinator.snapshots.collect { snapshot ->
                if (snapshot.message.isNotBlank()) {
                    modelImportStatus = snapshot.message
                    modelImportRunning = snapshot.running
                }
            }
        }
        // A dynamically registered system screen-off receiver needs no
        // extra permission. onPause/onStop remain fallback stop paths if
        // registration fails on a particular Android implementation.
        runCatching {
            registerReceiver(screenOffReceiver, IntentFilter(Intent.ACTION_SCREEN_OFF))
            screenOffReceiverRegistered = true
        }

        secureLockEnabled = AstraAppLock.enabled(this)
        backgroundLockDelayMillis = AstraAppLock.backgroundDelayMillis(this)
        idleTimeoutMillis = AstraAppLock.idleTimeoutMillis(this)
        workspaceUnlocked = AstraAppLockPolicy.unlockedOnColdLaunch(secureLockEnabled)
        AstraAppLock.protectRecentsAndScreenshots(this, secureLockEnabled)

        tts = TextToSpeech(
            this,
            this
        )

        initializeRecognizer()

        val storage =
            AstraStorage(this)

        val dialogue = AstraDialogue()
        val workflowSession = AstraWorkflowSession()
        val vocabularyStore = AstraVocabularyStore(
            java.io.File(applicationContext.noBackupFilesDir, "languages/vocabulary")
        )

        val processor = AstraProcessor(
            RussianTutor(storage::getInt, storage::setInt, vocabularyStore),
            AstraMultilingualTutor(
                storage::getInt, storage::setInt,
                storage::getString, storage::setString,
                vocabularyStore
            ),
            AstraFinanceCourse(storage::getInt, storage::setInt),
            AstraMathCourse(storage::getInt, storage::setInt),
            AstraEnglishCourse(storage::getInt, storage::setInt),
            AstraTradingCourse(storage::getInt, storage::setInt),
            AstraMasterclass(storage::getInt, storage::setInt),
            EverydayAssistant(storage::getString, storage::setString),
            dialogue
        )

        setContent {

            MaterialTheme(
                typography = AstraReadableTypography,
                colorScheme = darkColorScheme(
                    primary = AstraAurora.cyan,
                    onPrimary = AstraAurora.background,
                    primaryContainer = Color(0xFF263E58),
                    onPrimaryContainer = AstraAurora.ink,
                    background = AstraAurora.background,
                    onBackground = AstraAurora.ink,
                    surface = AstraAurora.surface,
                    onSurface = AstraAurora.ink,
                    surfaceVariant = AstraAurora.raised,
                    onSurfaceVariant = AstraAurora.muted,
                    secondary = AstraAurora.violet,
                    onSecondary = AstraAurora.background,
                    secondaryContainer = Color(0xFF303451),
                    tertiary = AstraAurora.mint,
                    outline = Color(0xFF566A86)
                )
            ) {
                // Gate before composing or loading any personal chats or notes.
                // Only the public, content-free locked surface renders here.
                if (AstraAppLockPolicy.requiresUnlock(
                        secureLockEnabled, workspaceUnlocked
                    )) {
                    AstraLockedWorkspace(
                        onRequestUnlock = { requestWorkspaceAuthentication() },
                        onOpenDeviceSecurity = {
                            startActivity(Intent(Settings.ACTION_SECURITY_SETTINGS))
                        }
                    )
                    return@MaterialTheme
                }

                val history = remember {

                    mutableStateListOf<ChatMessage>().apply {

                        addAll(
                            storage.loadHistory()
                        )

                        if (isEmpty()) {

                            add(
                                ChatMessage(
                                    "Astra",
                                    WELCOME
                                )
                            )
                        }
                    }
                }

                val notes = remember {

                    mutableStateListOf<String>().apply {

                        addAll(
                            storage.loadNotes()
                        )
                    }
                }

                val tasks = remember {

                    mutableStateListOf<String>().apply {

                        addAll(
                            storage.loadTasks()
                        )
                    }
                }

                val completed = remember {

                    mutableStateListOf<String>().apply {

                        addAll(
                            storage.loadCompletedTasks()
                        )
                    }
                }

                var input by remember {
                    mutableStateOf("")
                }

                var activeResearchCount by remember {
                    mutableIntStateOf(0)
                }

                var dialogueAwaiting by remember {
                    mutableStateOf(false)
                }
                var chatGeneration by remember { mutableIntStateOf(0) }
                // This trainable neural adapter is separate from immutable GGUF weights.
                val neuralLearner = remember {
                    AstraContinualLearning(
                        java.io.File(
                            applicationContext.noBackupFilesDir,
                            "neural/topic-adapter.bin"
                        )
                    )
                }
                val localBooks = remember {
                    AstraBookLibrary(
                        java.io.File(applicationContext.noBackupFilesDir, "knowledge/books"),
                        pdfContext = applicationContext
                    )
                }
                var importedBookCount by remember {
                    mutableIntStateOf(localBooks.listBooks().size)
                }
                var useBooksInChat by remember {
                    mutableStateOf(storage.getBoolean("astra_use_books_in_chat"))
                }
                var bookImportRunning by remember { mutableStateOf(false) }
                var bookImportStatus by remember { mutableStateOf("") }
                var linkedLibraryFolder by remember {
                    mutableStateOf(AstraFolderAccess.linked(applicationContext))
                }
                var folderImportStatus by remember { mutableStateOf("") }
                var allFilesGranted by remember {
                    mutableStateOf(Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
                        Environment.isExternalStorageManager())
                }
                var confirmClearBooks by remember { mutableStateOf(false) }
                var selectedVocabularyLanguage by remember {
                    mutableStateOf("setswana")
                }
                var vocabularyLanguageMenuOpen by remember { mutableStateOf(false) }
                var vocabularyImportRunning by remember { mutableStateOf(false) }
                var vocabularyImportStatus by remember { mutableStateOf("") }
                var confirmClearVocabulary by remember { mutableStateOf(false) }
                var importedVocabularyCount by remember {
                    mutableIntStateOf(runCatching {
                        vocabularyStore.list("setswana").size
                    }.getOrDefault(0))
                }
                val onDeviceBrain = remember {
                    AstraOnDeviceBrain(applicationContext, neuralLearner, localBooks)
                }
                var neuralTrainingEnabled by remember {
                    mutableStateOf(storage.getBoolean("astra_neural_learning_opt_in"))
                }
                var neuralTrainingSteps by remember {
                    mutableIntStateOf(neuralLearner.status().steps)
                }
                var knowledgeSyncRunning by remember { mutableStateOf(false) }
                var knowledgeSyncStatus by remember { mutableStateOf("") }
                var offlineJob by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }
                var offlineAnswerMessageIndex by remember { mutableIntStateOf(-1) }
                // Grounded-memory prompts use an isolated local model context.
                var privateInferenceCounter by remember { mutableIntStateOf(0) }
                val offlineTestPrefs = remember {
                    applicationContext.getSharedPreferences("astra", Context.MODE_PRIVATE)
                }
                var offlineModelTestStatus by remember {
                    val selfTestWarning =
                        if (offlineTestPrefs.getBoolean("astra_offline_test_incomplete", false))
                            "PREVIOUS OFFLINE TEST WAS INTERRUPTED. The Android process may " +
                                "have crashed or been stopped during native inference. " +
                                "Last stage: " +
                                offlineTestPrefs.getString("astra_offline_test_stage", "unknown") +
                                ". " + AstraProcessExitReason.latest(applicationContext) +
                                " Keep the imported model; collect a crash log before retrying."
                        else ""
                    mutableStateOf(
                        listOfNotNull(
                            selfTestWarning.takeIf { it.isNotBlank() },
                            AstraInferenceCheckpoint.interruptedSummary(applicationContext)
                        ).joinToString("\n\n")
                    )
                }
                var offlineModelTestRunning by remember { mutableStateOf(false) }
                var languageBenchmarkRunning by remember { mutableStateOf(false) }
                var languageBenchmarkStatus by remember { mutableStateOf("") }
                var reasoningBenchmarkRunning by remember { mutableStateOf(false) }
                var reasoningBenchmarkStatus by remember { mutableStateOf("") }
                var benchmarkHistory by remember {
                    mutableStateOf(storage.getString("astra_private_benchmark_trends", ""))
                }
                var showBenchmarkHistory by remember { mutableStateOf(false) }
                var languageBenchmarkJob by remember {
                    mutableStateOf<kotlinx.coroutines.Job?>(null)
                }
                var confirmOneTimeModelDownload by remember { mutableStateOf(false) }
                var modelDownloadJob by remember {
                    mutableStateOf<kotlinx.coroutines.Job?>(null)
                }

                var tab by rememberSaveable {
                    mutableIntStateOf(0)
                }
                // A Files selection may return after lock-screen recomposition.
                // Bring the verified progress/error back to Settings once the
                // owner has unlocked their private workspace.
                LaunchedEffect(modelSetupRequested, workspaceUnlocked) {
                    if (modelSetupRequested &&
                        (!secureLockEnabled || workspaceUnlocked)
                    ) {
                        tab = 4
                        modelSetupRequested = false
                    }
                }
                // Re-open the subject catalog instead of retaining an old topic.
                var studyOpenToken by remember { mutableIntStateOf(0) }
                // Keep the current course selected while a lesson opens in Chat.
                // This is UI state only; do not copy lesson or private content.
                var studySelectedId by rememberSaveable {
                    mutableStateOf<String?>(null)
                }

                var showFindInChat by remember { mutableStateOf(false) }
                var findInChatQuery by remember { mutableStateOf("") }
                var showMemorySearch by remember { mutableStateOf(false) }
                var memorySearchQuery by remember { mutableStateOf("") }

                var showClearDialog by remember {
                    mutableStateOf(false)
                }

                val archivedChats = remember {
                    mutableStateListOf<AstraChatArchive.Chat>().apply {
                        addAll(storage.loadArchivedChats())
                    }
                }
                var showChatSwitcher by remember { mutableStateOf(false) }
                var showArchiveFullDialog by remember { mutableStateOf(false) }
                var activeChatTitle by remember {
                    mutableStateOf(storage.getString("astra_active_chat_title", ""))
                }
                var chatSearchQuery by remember { mutableStateOf("") }
                var renameActiveChat by remember { mutableStateOf(false) }
                var renameArchivedChatId by remember { mutableStateOf<String?>(null) }
                var renameChatDraft by remember { mutableStateOf("") }
                var deleteChatId by remember { mutableStateOf<String?>(null) }
                var returnToChatLibrary by remember { mutableStateOf(false) }
                var navigationPopupOpen by remember { mutableStateOf(false) }
                var commandDeckExpanded by remember { mutableStateOf(false) }
                // Track actual top-level destinations rather than exiting on Back.
                // The stack is UI-only; no private conversation data is copied.
                val tabBackStack = remember { mutableStateListOf<Int>() }
                var restoringTabFromBack by remember { mutableStateOf(false) }
                var observedTab by remember { mutableIntStateOf(tab) }
                LaunchedEffect(tab) {
                    if (tab != observedTab) {
                        if (restoringTabFromBack) {
                            restoringTabFromBack = false
                        } else {
                            tabBackStack.add(observedTab)
                            if (tabBackStack.size > 20) tabBackStack.removeAt(0)
                        }
                        observedTab = tab
                    }
                }
                // A transition *to Chat* is still navigation. Enable Back
                // whenever a genuine previous destination exists, even when
                // Chat is the current tab; otherwise Android would exit.
                val previousScreen = AstraTabBackPolicy.previous(tab, tabBackStack)
                val chatRootBackOpensNavigation =
                    AstraTabBackPolicy.rootOpensNavigation(tab, tabBackStack)
                fun returnToPreviousDestination(target: AstraTabBackPolicy.Target) {
                    // Consume the exact remembered route. A visible return
                    // link and Android Back must agree on the same target,
                    // rather than appending duplicate destinations.
                    while (tabBackStack.size > target.remainingHistory) {
                        tabBackStack.removeAt(tabBackStack.lastIndex)
                    }
                    restoringTabFromBack = true
                    tab = target.tab
                }
                BackHandler(
                    enabled = navigationPopupOpen || showChatSwitcher ||
                        commandDeckExpanded || showFindInChat || showMemorySearch ||
                        previousScreen != null || chatRootBackOpensNavigation
                ) {
                    when {
                        navigationPopupOpen -> navigationPopupOpen = false
                        showChatSwitcher -> showChatSwitcher = false
                        showFindInChat -> showFindInChat = false
                        showMemorySearch -> showMemorySearch = false
                        commandDeckExpanded -> commandDeckExpanded = false
                        previousScreen != null ->
                            returnToPreviousDestination(previousScreen)
                        chatRootBackOpensNavigation -> {
                            // Android Back at Chat root opens the existing
                            // navigation tray instead of finishing the app.
                            // Back again dismisses that tray and leaves the
                            // active chat, local model and drafts untouched.
                            navigationPopupOpen = true
                        }
                    }
                }


                var pendingBackupRestore by remember {
                    mutableStateOf<AstraBackupCodec.Payload?>(null)
                }

                var selectedMessage by remember {
                    mutableStateOf<ChatMessage?>(null)
                }
                var messageToSaveAsNote by remember {
                    mutableStateOf<ChatMessage?>(null)
                }

                var editingNoteIndex by remember {
                    mutableIntStateOf(-1)
                }

                var editingNoteText by remember {
                    mutableStateOf("")
                }

                var deleteNoteIndex by remember {
                    mutableIntStateOf(-1)
                }

                var autoSendVoice by remember {

                    mutableStateOf(
                        storage.getBoolean(
                            "auto_send_voice"
                        )
                    )
                }

                var speakResponses by remember {

                    mutableStateOf(
                        storage.getBoolean(
                            "speak_responses"
                        )
                    )
                }

                var localOnlyTts by remember {

                    mutableStateOf(
                        storage.getBoolean(
                            "local_only_tts",
                            true
                        )
                    )
                }

                var allowSystemSpeech by remember {

                    mutableStateOf(
                        storage.getBoolean(
                            "allow_system_speech"
                        )
                    )
                }

                var voiceError by remember {
                    mutableStateOf("")
                }

                var speechLanguage by remember {
                    mutableStateOf(
                        SpeechLanguage.fromTag(
                            storage.getString("speech_language", "en-US")
                        )
                    )
                }

                var speechLanguageMenuOpen by remember {
                    mutableStateOf(false)
                }

                var aiReplyLanguage by remember {
                    mutableStateOf(AstraReplyLanguage.fromId(
                        storage.getString("astra_ai_reply_language", "auto")
                    ))
                }
                var aiReplyLanguageMenuOpen by remember { mutableStateOf(false) }
                var adaptiveReasoningEnabled by remember {
                    mutableStateOf(storage.getBoolean("astra_adaptive_reasoning", false))
                }

                var toolInput by remember {
                    mutableStateOf("")
                }

                var toolOutput by remember {
                    mutableStateOf("")
                }
                var toolOutputShareable by remember { mutableStateOf(false) }

                val keyboard =
                    LocalSoftwareKeyboardController.current

                val research = remember {
                    WikipediaResearch()
                }

                val researchScope = rememberCoroutineScope()

                // One shared list state for chat and search-result navigation.
                // User drags suspend auto-follow until they reach the end again.
                val scroll = rememberLazyListState()
                var followNewest by remember { mutableStateOf(true) }
                val userDraggingChat by scroll.interactionSource.collectIsDraggedAsState()

                fun currentArchiveRecord(): AstraChatArchive.Chat? {
                    if (history.none { it.role == "You" }) return null
                    val messages = history.map {
                        AstraChatArchive.Message(it.role, it.text)
                    }
                    return AstraChatArchive.Chat(
                        java.util.UUID.randomUUID().toString(),
                        activeChatTitle.ifBlank { AstraChatArchive.title(messages) },
                        messages
                    )
                }

                // Stop native generation before archiving or replacing the
                // active transcript, preserving the text already generated.
                fun interruptOfflineForTransition() {
                    if (offlineJob != null) {
                        onDeviceBrain.requestGenerationStop()
                        offlineJob?.cancel()
                        val messageIndex = offlineAnswerMessageIndex
                        if (messageIndex in history.indices &&
                            history[messageIndex].role == "Astra"
                        ) {
                            val existing = history[messageIndex].text
                            val updated = if (existing == "ASTRA // THINKING OFFLINE...")
                                "Offline response interrupted."
                            else existing + "\n\n[Response interrupted]"
                            history[messageIndex] = ChatMessage("Astra", updated)
                        }
                    }
                    // Retain the job until its finally block completes. A cancelled
                    // coroutine may still be draining a native inference call.
                    offlineAnswerMessageIndex = -1
                }

                fun startNewConversation() {
                    interruptOfflineForTransition()
                    val nextArchive = AstraChatLibrary.archive(
                        archivedChats.toList(), currentArchiveRecord()
                    )
                    if (nextArchive == null) {
                        // Ask the user to manage storage; never evict history
                        // simply because they started another conversation.
                        showArchiveFullDialog = true
                        return
                    }
                    storage.saveArchivedChats(nextArchive)
                    archivedChats.clear()
                    archivedChats.addAll(nextArchive)
                    chatGeneration++
                    followNewest = true
                    activeChatTitle = ""
                    storage.setString("astra_active_chat_title", "")
                    history.clear()
                    history.add(ChatMessage("Astra", WELCOME))
                    dialogue.reset()
                    workflowSession.reset()
                    dialogueAwaiting = false
                    input = ""
                    tab = 0
                    storage.save(
                        history.toList(), notes.toList(), tasks.toList(), completed.toList()
                    )
                }

                fun switchToConversation(chat: AstraChatArchive.Chat) {
                    interruptOfflineForTransition()
                    val next = AstraChatLibrary.activate(
                        archivedChats.toList(), chat.id, currentArchiveRecord()
                    ) ?: return
                    // Persist the complete swap before replacing the current
                    // transcript. No unrelated saved thread is discarded.
                    storage.saveArchivedChats(next.archived)
                    archivedChats.clear()
                    archivedChats.addAll(next.archived)
                    chatGeneration++
                    followNewest = true
                    activeChatTitle = next.active.title
                    storage.setString("astra_active_chat_title", activeChatTitle)
                    chatSearchQuery = ""
                    history.clear()
                    history.addAll(next.active.messages.map {
                        ChatMessage(it.role, it.text)
                    })
                    if (history.isEmpty()) history.add(ChatMessage("Astra", WELCOME))
                    dialogue.reset()
                    workflowSession.reset()
                    dialogueAwaiting = false
                    input = ""
                    tab = 0
                    storage.save(
                        history.toList(), notes.toList(), tasks.toList(), completed.toList()
                    )
                }

                fun persist() {

                    storage.save(
                        history.toList(),
                        notes.toList(),
                        tasks.toList(),
                        completed.toList()
                    )
                }

                fun copyText(
                    value: String
                ) {

                    val clipboard =
                        getSystemService(
                            Context.CLIPBOARD_SERVICE
                        ) as ClipboardManager

                    clipboard.setPrimaryClip(
                        ClipData.newPlainText(
                            "Astra",
                            value
                        )
                    )

                    Toast.makeText(
                        this@MainActivity,
                        "Copied",
                        Toast.LENGTH_SHORT
                    ).show()
                }

                fun shareText(
                    value: String
                ) {

                    val intent = Intent(
                        Intent.ACTION_SEND
                    ).apply {

                        type = "text/plain"

                        putExtra(
                            Intent.EXTRA_TEXT,
                            value
                        )
                    }

                    startActivity(
                        Intent.createChooser(
                            intent,
                            "Share"
                        )
                    )
                }

                // All model output stays on-device and streams into the active bubble.
                fun enqueueOffline(
                    displayMessage: String,
                    prompt: String,
                    grounding: AstraGroundedMemory.Request? = null,
                    modelOnly: Boolean = false,
                    isolatedReview: Boolean = false,
                    calculationQuestion: String? = null
                ) {
                    require(!isolatedReview || (modelOnly && grounding == null))
                    require(calculationQuestion == null ||
                        (modelOnly && grounding == null && !isolatedReview))
                    if (modelImportRunning) {
                        history.add(ChatMessage(
                            "Astra", "An offline model is being imported. Ask again after import."
                        ))
                        persist()
                        return
                    }
                    if (offlineModelTestRunning) {
                        history.add(ChatMessage(
                            "Astra",
                            "The offline AI self-test is running. Try again when it finishes."
                        ))
                        persist()
                        return
                    }
                    if (offlineJob != null) {
                        history.add(ChatMessage(
                            "Astra", "A response is already being generated. Stop it first."
                        ))
                        persist()
                        return
                    }
                    // Explicit transcript review uses only the active chat.
                    // Do not ask the model to invent what it said previously.
                    val chatReview = if (grounding == null && !modelOnly) {
                        AstraChatReview.respond(
                            prompt,
                            history.map { AstraChatArchive.Message(it.role, it.text) }
                        )
                    } else null
                    if (chatReview != null) {
                        history.add(ChatMessage("You", displayMessage))
                        history.add(ChatMessage("Astra", chatReview))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        persist()
                        return
                    }
                    // Only explicit grounded questions capture private memories.
                    // Ordinary Qwen3 questions continue to see chat turns only.
                    val groundedNotes = if (grounding != null) notes.toList() else emptyList()
                    val groundedTasks = if (grounding != null) tasks.toList() else emptyList()
                    val groundedCurrent = if (grounding != null) history.map {
                        AstraChatArchive.Message(it.role, it.text)
                    } else emptyList()
                    val groundedArchived =
                        if (grounding != null) archivedChats.toList() else emptyList()
                    // Search the retained chat, not just the latest 160 messages.
                    // AstraConversationContext still sends only eight short,
                    // bounded, same-chat excerpts to the reloaded native model.
                    // For short, ambiguous continuations, anchor the current
                    // prompt to the immediately preceding same-chat exchange.
                    // Quoted model text is untrusted and never private memory.
                    val focusedPrompt = if (grounding == null && !modelOnly) {
                        AstraFollowUpAnchor.enrich(
                            prompt,
                            history.map { AstraChatArchive.Message(it.role, it.text) }
                        )
                    } else prompt
                    val turns = AstraConversationHistory.forRecovery(history)
                        .let { retained ->
                            if (isolatedReview) emptyList()
                            else if (calculationQuestion != null) emptyList()
                            else if (modelOnly) retained.takeLast(AstraModelOnly.previousTurnCount(
                                retained.map { AstraChatArchive.Message(it.role, it.text) }
                            )) else retained
                        }
                        .filterNot { entry ->
                            // Save interrupted partials in the visible chat,
                            // but never replay them as a finished assistant
                            // statement after a native reload or Stop/retry.
                            entry.role == "Astra" &&
                                AstraInterruptedReply.isIncomplete(entry.text)
                        }.mapNotNull { entry ->
                            val role = when (entry.role) {
                                "You" -> "user"
                                "Astra" -> "assistant"
                                else -> null
                            }
                            role?.let { AstraOnDeviceBrain.Turn(it, entry.text) }
                        } + AstraOnDeviceBrain.Turn("user", focusedPrompt)
                    val generation = chatGeneration
                    val placeholder = "ASTRA // THINKING OFFLINE..."
                    var displayed = placeholder
                    history.add(ChatMessage("You", displayMessage))
                    history.add(ChatMessage("Astra", placeholder))
                    while (history.size > MAX_HISTORY) history.removeAt(0)
                    val target = history.lastIndex
                    offlineAnswerMessageIndex = target
                    persist()
                    activeResearchCount++

                    val job = researchScope.launch {
                        val runningJob = coroutineContext[kotlinx.coroutines.Job]
                        fun stillActiveBubble(): Boolean =
                            chatGeneration == generation &&
                                target in history.indices &&
                                history[target].role == "Astra" &&
                                history[target].text == displayed

                        var groundedFooter = ""
                        var groundedBrief: AstraGroundedMemory.Brief? = null
                        var calculated: AstraCalculationAssist.Computed? = null
                        try {
                            var effectiveTurns = turns
                            var effectiveGeneration = generation
                            if (isolatedReview) {
                                // Review only the explicitly supplied question/answer pair.
                                privateInferenceCounter--
                                effectiveGeneration = privateInferenceCounter
                            }
                            if (grounding != null) {
                                if (!stillActiveBubble()) return@launch
                                val scanning = "Finding relevant private evidence on this phone..."
                                history[target] = ChatMessage("Astra", scanning)
                                displayed = scanning
                                val brief = withContext(Dispatchers.Default) {
                                    AstraGroundedMemory.retrieve(
                                        grounding, groundedNotes, groundedTasks,
                                        groundedCurrent, groundedArchived
                                    )
                                }
                                if (!stillActiveBubble()) return@launch
                                if (brief.evidence.isEmpty()) {
                                    history[target] = ChatMessage(
                                        "Astra",
                                        "I found no relevant user-written evidence in your " +
                                            "local notes, tasks or conversations. I won't " +
                                            "invent a personal memory; try a different topic."
                                    )
                                    persist()
                                    return@launch
                                }
                                groundedBrief = brief
                                groundedFooter = brief.sourceFooter()
                                if (!onDeviceBrain.hasLocalModel()) {
                                    history[target] = ChatMessage(
                                        "Astra",
                                        "I located this private evidence. For an AI analysis, " +
                                            "import Qwen3 once under Settings.\n\n" +
                                            groundedFooter
                                    )
                                    persist()
                                    return@launch
                                }
                                // Distinct negative engine context prevents old
                                // conversations contaminating grounded answers.
                                privateInferenceCounter--
                                effectiveGeneration = privateInferenceCounter
                                effectiveTurns = listOf(
                                    AstraOnDeviceBrain.Turn(
                                        "user", brief.modelPrompt()
                                    )
                                )
                            }
                            if (calculationQuestion != null) {
                                // Explicit assisted route only. Use a fresh, bounded planning
                                // pass without streaming or retaining the raw proposed plan.
                                if (!stillActiveBubble()) return@launch
                                val planning = "Preparing an independently checkable calculation..."
                                history[target] = ChatMessage("Astra", planning)
                                displayed = planning
                                privateInferenceCounter--
                                val proposal = try {
                                    onDeviceBrain.reply(
                                        listOf(AstraOnDeviceBrain.Turn("user",
                                            AstraCalculationAssist.planningPrompt(calculationQuestion))),
                                        privateInferenceCounter,
                                        diagnosticMaxTokens = 128,
                                        diagnosticIsolated = true,
                                        modelOnly = true
                                    )
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (error: Exception) {
                                    AstraPrivateError.forOwner(AstraPrivateError.Operation.MODEL_CHAT, error)
                                }
                                if (!stillActiveBubble()) return@launch
                                calculated = AstraCalculationAssist.evaluate(calculationQuestion, proposal)
                                val verified = calculated
                                if (verified == null) {
                                    history[target] = ChatMessage("Astra",
                                        "No valid exact calculation could be established from the proposed expression. " +
                                            "Try a shorter question with explicit numbers, or ask in ordinary chat.")
                                    persist()
                                    return@launch
                                }
                                // Synthesis is isolated from the planning cache and private memory.
                                privateInferenceCounter--
                                effectiveGeneration = privateInferenceCounter
                                effectiveTurns = listOf(AstraOnDeviceBrain.Turn("user",
                                    AstraCalculationAssist.synthesisPrompt(calculationQuestion, verified)))
                            }
                            val response = try {
                                onDeviceBrain.reply(
                                    effectiveTurns, effectiveGeneration,
                                    visibleUserMessage = displayMessage,
                                    memoryGrounded = grounding != null,
                                    modelOnly = modelOnly || calculated != null,
                                    memoryBrief = groundedBrief,
                                    ownerRequest = when {
                                        isolatedReview -> null
                                        calculationQuestion != null -> calculationQuestion
                                        grounding != null -> grounding.question
                                        modelOnly || displayMessage.startsWith("ask ai ", ignoreCase = true) -> prompt
                                        else -> displayMessage
                                    },
                                    allowAutomaticReferences = calculated == null &&
                                        AstraInferenceIntent.allowsAutomaticReferences(prompt, focusedPrompt),
                                    calculatorSynthesis = calculated
                                ) { partial ->
                                    // Compose state and conversation history are
                                    // mutated on the UI thread, not the model thread.
                                    withContext(Dispatchers.Main.immediate) {
                                        if (stillActiveBubble()) {
                                            val visible = if (isolatedReview)
                                                AstraCognitiveReview.label(partial) else partial
                                            history[target] = ChatMessage("Astra", visible)
                                            displayed = visible
                                        }
                                    }
                                }
                            } catch (cancel: CancellationException) {
                                throw cancel
                            } catch (error: Exception) {
                                AstraPrivateError.forOwner(
                                    AstraPrivateError.Operation.MODEL_CHAT, error
                                )
                            }
                            if (stillActiveBubble()) {
                                val visibleResponse = if (grounding != null) {
                                    "ON-DEVICE AI INTERPRETATION · check against sources\n\n" +
                                        response + "\n\n" + groundedFooter
                                } else if (calculated != null) {
                                    "CALCULATOR-ASSISTED AI INTERPRETATION\n\n" +
                                        response + "\n\n" +
                                        (AstraCalculationAssist.synthesisWarning(
                                            calculationQuestion.orEmpty(), calculated, response
                                        )?.let { "$it\n\n" } ?: "") + calculated.footer()
                                } else if (isolatedReview) AstraCognitiveReview.label(response)
                                else response
                                history[target] = ChatMessage("Astra", visibleResponse)
                                persist()
                                if (speakResponses && grounding == null &&
                                    !response.startsWith("Offline model unavailable:")) {
                                    speak(response, localOnlyTts)
                                }
                            }
                        } catch (cancel: CancellationException) {
                            // Preserve already streamed text; never leave a
                            // permanent 'thinking' placeholder in saved chat.
                            if (stillActiveBubble()) {
                                val stopped = if (displayed == placeholder)
                                    "Offline response stopped."
                                else displayed + "\n\n[Response stopped]" +
                                    if (groundedFooter.isNotBlank()) {
                                        "\n\n" + groundedFooter
                                    } else ""
                                history[target] = ChatMessage("Astra", stopped)
                                persist()
                            }
                            throw cancel
                        } finally {
                            // A cancelled old chat must not clear a newer job.
                            if (offlineJob === runningJob) {
                                offlineJob = null
                                offlineAnswerMessageIndex = -1
                            }
                            activeResearchCount = (activeResearchCount - 1).coerceAtLeast(0)
                        }
                    }
                    offlineJob = job
                    input = ""
                    keyboard?.hide()
                }

                fun submit(
                    raw: String
                ) {

                    val message = raw.trim()

                    // The benchmark uses the same native Qwen session. A real
                    // user conversation takes priority over test generations.
                    languageBenchmarkJob?.cancel()

                    if (message.isEmpty()) {
                        return
                    }

                    // A real user action takes priority over Mission Control.
                    // Do not reopen the dashboard after the reply completes.
                    commandDeckExpanded = false

                    // A deliberate Send always returns focus to the newest reply.
                    followNewest = true

                    // Return the conversation to its spacious default after sending.
                    commandDeckExpanded = false
                    val normalized = AstraInput.normalize(message)

                    // Owner-requested pure model conversation must run before
                    // deterministic answers, local actions, memory and book routing.
                    // Preserve the visible prefix for retry and restart provenance.
                    AstraModelOnly.question(message)?.let { question ->
                        dialogue.dismissIncompletePrompt()
                        workflowSession.reset()
                        dialogueAwaiting = false
                        enqueueOffline(message, question, modelOnly = true)
                        return
                    }

                    // Only an explicit owner request enables read-only model-led arithmetic.
                    // Never interpret ordinary model output as a tool call.
                    AstraCalculationAssist.question(message)?.let { question ->
                        if (question.length !in 1..AstraCalculationAssist.MAX_QUESTION) {
                            history.add(ChatMessage("You", message))
                            history.add(ChatMessage("Astra", "Enter a calculation question of 1–650 characters."))
                            while (history.size > MAX_HISTORY) history.removeAt(0)
                            persist()
                            input = ""
                            keyboard?.hide()
                            return
                        }
                        dialogue.dismissIncompletePrompt()
                        workflowSession.reset()
                        dialogueAwaiting = false
                        enqueueOffline(message, question, modelOnly = true,
                            calculationQuestion = question)
                        return
                    }

                    // Owner-initiated ACIE audit precedes scripted reviews and actions.
                    // Only the immediately preceding completed exchange is eligible.
                    when (val review = AstraCognitiveReview.resolve(
                        message, history.map { AstraChatArchive.Message(it.role, it.text) }
                    )) {
                        AstraCognitiveReview.Result.NotRequested -> Unit
                        else -> {
                            if (offlineJob != null || modelImportRunning || offlineModelTestRunning) return
                            dialogue.dismissIncompletePrompt()
                            workflowSession.reset()
                            dialogueAwaiting = false
                            when (review) {
                                is AstraCognitiveReview.Result.Native -> {
                                    enqueueOffline(message, review.prompt, modelOnly = true,
                                        isolatedReview = true)
                                }
                                is AstraCognitiveReview.Result.Local -> {
                                    history.add(ChatMessage("You", message))
                                    history.add(ChatMessage("Astra", review.answer))
                                    while (history.size > MAX_HISTORY) history.removeAt(0)
                                    persist()
                                    input = ""
                                    keyboard?.hide()
                                }
                                AstraCognitiveReview.Result.NotRequested -> Unit
                            }
                            return
                        }
                    }

                    // A cross-feature Discuss draft is a question, never an
                    // executable task/note/command even when the quoted
                    // reference contains apparent instructions. Clear stale
                    // pending actions and route only to local Qwen inference.
                    if (AstraWorkspaceHandoff.isModelDraft(message)) {
                        dialogue.dismissIncompletePrompt()
                        workflowSession.reset()
                        dialogueAwaiting = false
                        enqueueOffline(message, message)
                        return
                    }

                    // The owner may explicitly ask to continue an immediately
                    // preceding book-grounded reply. Re-run source retrieval
                    // with that prior question, without carrying its generated
                    // answer as evidence. Never access the book implicitly
                    // on a generic "continue" or across separate chats.
                    when (val bookFollowUp = AstraBookFollowUp.resolve(
                        message,
                        history.map {
                            AstraChatArchive.Message(it.role, it.text)
                        }
                    )) {
                        is AstraBookFollowUp.Result.Ready -> {
                            dialogue.dismissIncompletePrompt()
                            workflowSession.reset()
                            dialogueAwaiting = false
                            enqueueOffline(message, bookFollowUp.modelPrompt)
                            return
                        }
                        AstraBookFollowUp.Result.MissingAnchor -> {
                            history.add(ChatMessage("You", message))
                            history.add(ChatMessage(
                                "Astra",
                                "I cannot identify a completed book-grounded " +
                                    "reply immediately before this request. " +
                                    "Ask your book a specific question first " +
                                    "(for example, 'ask my books bond duration'). " +
                                    "I will not guess or silently open private files."
                            ))
                            while (history.size > MAX_HISTORY) history.removeAt(0)
                            input = ""
                            persist()
                            keyboard?.hide()
                            return
                        }
                        AstraBookFollowUp.Result.NotRequested -> Unit
                    }

                    // Natural requests that explicitly refer to the
                    // owner's own books must go directly through the
                    // established offline retrieval / citation checks, before
                    // any state-changing workflow or keyword-based commands.
                    // Ordinary questions and mere book mentions stay in
                    // their existing routes; no silent document access.
                    if (AstraBookQuery.extract(message) != null) {
                        dialogue.dismissIncompletePrompt()
                        workflowSession.reset()
                        dialogueAwaiting = false
                        enqueueOffline(message, message)
                        return
                    }

                    // A natural explanation request may follow an exact local
                    // calculator result. Recompute the original operands from
                    // the most recent completed same-chat user/assistant pair.
                    // Do not trust unverified model prose, interrupted output
                    // or a result copied from a different conversation.
                    AstraVerifiedCalculationFollowUp.explain(
                        message, history.map {
                            AstraChatArchive.Message(it.role, it.text)
                        }
                    )?.let { verifiedExplanation ->
                        dialogue.dismissIncompletePrompt()
                        workflowSession.reset()
                        dialogueAwaiting = false
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", verifiedExplanation))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    // Explicit questions about a fictional bond's original
                    // and corrected maturity use only this chat's owner-written
                    // numerical premises. Never trust a model-generated
                    // maturity, invert the risk implication, or open archives.
                    AstraBondMaturityContext.respond(
                        message, history.map {
                            AstraChatArchive.Message(it.role, it.text)
                        }
                    )?.let { verifiedBondAnswer ->
                        dialogue.dismissIncompletePrompt()
                        workflowSession.reset()
                        dialogueAwaiting = false
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", verifiedBondAnswer))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    // Only a user-authored, explicitly prefixed plan can trigger
                    // local actions. Every step is simulated before the owner
                    // types 'confirm workflow'; model-generated text never runs it.
                    // Keep original newlines for multi-line plans.
                    val workflowSnapshot = AstraWorkflow.Snapshot(
                        tasks.toList(), completed.toList(), notes.toList(),
                        AstraWorkflow.decodeItems(
                            storage.getString("astra_shopping_items", "")
                        ),
                        AstraWorkflow.decodeItems(
                            storage.getString("astra_habits", "")
                        )
                    )
                    val workflow = workflowSession.handle(message, workflowSnapshot)
                        ?: if (message != normalized) {
                            workflowSession.handle(normalized, workflowSnapshot)
                        } else null
                    if (workflow != null) {
                        var reply = workflow.text
                        val next = workflow.apply
                        dialogue.dismissIncompletePrompt()
                        if (next != null) {
                            try {
                                // Persist first; only then replace UI collections.
                                storage.commitWorkflow(next)
                                tasks.clear()
                                tasks.addAll(next.tasks)
                                completed.clear()
                                completed.addAll(next.completed)
                                notes.clear()
                                notes.addAll(next.notes)
                                dialogue.reset()
                                workflowSession.reset()
                            } catch (failure: Exception) {
                                reply = AstraPrivateError.forOwner(
                                    AstraPrivateError.Operation.WORKFLOW_SAVE, failure
                                )
                            }
                        }
                        dialogueAwaiting = reply.startsWith("WORKFLOW PREVIEW")
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", reply))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    // One-time special access is always owner-approved in Android
                    // Settings. Queries read only filenames from shared storage;
                    // never other apps' sandbox data, media bodies or contacts.
                    val sharedFileQuery = AstraSharedStorageSearch.parse(normalized)
                    if (sharedFileQuery != null) {
                        val authorized = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
                            Environment.isExternalStorageManager()
                        val placeholder = "Searching shared filenames on this phone..."
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", if (authorized) placeholder else
                            "Shared file search is off. Enable optional All files access " +
                                "under Astra Settings, then try again."))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        val target = history.lastIndex
                        input = ""
                        persist()
                        keyboard?.hide()
                        if (authorized) {
                            val originalGeneration = chatGeneration
                            researchScope.launch {
                                val reply = try {
                                    withContext(Dispatchers.IO) {
                                        AstraSharedStorageSearch.search(
                                            Environment.getExternalStorageDirectory(),
                                            sharedFileQuery
                                        ).render(sharedFileQuery)
                                    }
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (_: Exception) {
                                    "Shared file search could not read the selected storage. " +
                                        "Verify the Android permission and try again."
                                }
                                if (chatGeneration == originalGeneration &&
                                    history.getOrNull(target)?.text == placeholder) {
                                    history[target] = ChatMessage("Astra", reply)
                                    persist()
                                }
                            }
                        }
                        return
                    }

                    // An explicit spoken-language choice synchronizes
                    // dictation, spoken replies and local AI output preference.
                    // It does not download a speech model or claim Android
                    // already supports the selected offline locale.
                    AstraVoiceLanguageCommand.parse(normalized)?.let { chosen ->
                        speechLanguage = chosen.speech
                        aiReplyLanguage = chosen.reply
                        storage.setString("speech_language", chosen.speech.tag)
                        storage.setString("astra_ai_reply_language", chosen.reply.id)
                        selectOfflineVoice()
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra",
                            AstraVoiceLanguageCommand.confirmation(
                                chosen, offlineVoiceAvailable
                            )
                        ))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    AstraReplyLanguage.parseCommand(normalized)?.let { chosen ->
                        aiReplyLanguage = chosen
                        storage.setString("astra_ai_reply_language", chosen.id)
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage(
                            "Astra", AstraReplyLanguage.selectionMessage(chosen)
                        ))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    val neuralCommand = normalized.lowercase(Locale.ROOT).trim()
                    if (neuralCommand in setOf(
                            "learning status", "neural learning status",
                            "start neural learning", "stop neural learning",
                            "reset neural learning"
                        )
                    ) {
                        val reply = when (neuralCommand) {
                            "start neural learning" -> {
                                neuralTrainingEnabled = true
                                storage.setBoolean("astra_neural_learning_opt_in", true)
                                "On-device neural topic training enabled. It trains only " +
                                    "a small retrieval adapter, not Qwen3's GGUF weights."
                            }
                            "stop neural learning" -> {
                                neuralTrainingEnabled = false
                                storage.setBoolean("astra_neural_learning_opt_in", false)
                                "On-device neural topic training stopped. Your existing " +
                                    "local adapter weights are retained."
                            }
                            "reset neural learning" -> {
                                neuralTrainingEnabled = false
                                storage.setBoolean("astra_neural_learning_opt_in", false)
                                neuralLearner.reset()
                                neuralTrainingSteps = 0
                                "Training stopped and local neural adapter weights cleared."
                            }
                            else -> "Local neural topic training: " +
                                (if (neuralTrainingEnabled) "enabled" else "disabled") +
                                ". Updates: $neuralTrainingSteps. " +
                                "Qwen3 language-model weights are unchanged."
                        }
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", reply))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    // Explicit opt-in. No transcript or exact message is written
                    // to the training file: only bounded numeric neural weights.
                    if (neuralTrainingEnabled && AstraLearningSignals.eligible(normalized)) {
                        val trainingExample = normalized.take(350)
                        researchScope.launch(Dispatchers.IO) {
                            if (storage.getBoolean("astra_neural_learning_opt_in")) {
                                runCatching { neuralLearner.learn(trainingExample) }
                                    .getOrNull()?.let { state ->
                                        withContext(Dispatchers.Main) {
                                            neuralTrainingSteps = state.steps
                                        }
                                    }
                            }
                        }
                    }

                    // Evidence-grounded analysis is opt-in and runs on the phone.
                    // It cannot take actions, browse, or silently access memory.
                    val groundedRequest = AstraGroundedMemory.parse(message)
                    if (groundedRequest != null) {
                        enqueueOffline(message, groundedRequest.question, groundedRequest)
                        return
                    }

                    // Explicit review may inspect prior assistant mistakes.
                    // Keep this read-only, label model claims as unverified and
                    // never add assistant replies to the private user-memory index.
                    val chatReview = AstraConversationReview.respond(
                        normalized,
                        history.map { AstraChatArchive.Message(it.role, it.text) }
                    )
                    if (chatReview != null) {
                        dialogue.dismissIncompletePrompt()
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", chatReview))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        input = ""
                        persist()
                        keyboard?.hide()
                        return
                    }

                    // Explicit, source-grounded local recall. This search never
                    // sends notes, tasks or chat content to a language model.
                    val memoryRequest = AstraMemoryRecall.parse(message)
                    if (memoryRequest != null) {
                        // Capture a non-null sealed request before crossing the
                        // coroutine boundary; Kotlin cannot smart-cast a nullable
                        // closure capture inside the asynchronous when.
                        val selectedMemoryRequest: AstraMemoryRecall.Request = memoryRequest
                        val notesSnapshot = notes.toList()
                        val tasksSnapshot = tasks.toList()
                        val currentSnapshot = history.map {
                            AstraChatArchive.Message(it.role, it.text)
                        }
                        val archiveSnapshot = archivedChats.toList()
                        val generation = chatGeneration
                        val placeholder = "Searching private memory on this phone..."
                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", placeholder))
                        while (history.size > MAX_HISTORY) history.removeAt(0)
                        val target = history.lastIndex
                        persist()
                        input = ""
                        keyboard?.hide()
                        activeResearchCount += 1
                        researchScope.launch {
                            try {
                                val reply = withContext(Dispatchers.Default) {
                                    when (val request = selectedMemoryRequest) {
                                        is AstraMemoryRecall.Request.Overview ->
                                            AstraMemoryRecall.overview(
                                                notesSnapshot, tasksSnapshot,
                                                currentSnapshot, archiveSnapshot
                                            )
                                        is AstraMemoryRecall.Request.Search ->
                                            AstraMemoryRecall.find(
                                                request.term, notesSnapshot, tasksSnapshot,
                                                currentSnapshot, archiveSnapshot,
                                                notesOnly = request.notesOnly
                                            )
                                    }
                                }
                                if (chatGeneration == generation &&
                                    target in history.indices &&
                                    history[target].role == "Astra" &&
                                    history[target].text == placeholder) {
                                    history[target] = ChatMessage("Astra", reply)
                                    persist()
                                }
                            } catch (cancel: CancellationException) {
                                throw cancel
                            } catch (error: Exception) {
                                if (chatGeneration == generation &&
                                    target in history.indices &&
                                    history[target].text == placeholder) {
                                    history[target] = ChatMessage(
                                        "Astra",
                                        "Private memory search was interrupted. Please try again."
                                    )
                                    persist()
                                }
                            } finally {
                                activeResearchCount = (activeResearchCount - 1).coerceAtLeast(0)
                            }
                        }
                        return
                    }
                    // Explicit model request, always fulfilled on this phone.
                    if (message.startsWith("ask ai ", ignoreCase = true)) {
                        val prompt = message.substring(7).trim()
                        if (prompt.isNotBlank()) {
                            enqueueOffline(message, prompt)
                        } else {
                            history.add(ChatMessage("Astra", "Type a question after 'ask ai'."))
                            persist()
                            input = ""
                        }
                        return
                    }
                    // Explicit questions about imported books must reach
                    // local retrieval before finance, tutor or other fixed
                    // command handlers can intercept their wording.
                    if (AstraBookQuery.extract(normalized) != null) {
                        enqueueOffline(message, normalized)
                        return
                    }
                    val researchTopic = ResearchCommand.extract(normalized)
                    if (researchTopic != null) {
                        dialogue.dismissIncompletePrompt()
                        dialogueAwaiting = false
                        val placeholder =
                            "Searching Wikipedia for " + researchTopic + "..."

                        history.add(ChatMessage("You", message))
                        history.add(ChatMessage("Astra", placeholder))
                        while (history.size > MAX_HISTORY) {
                            history.removeAt(0)
                        }
                        val placeholderIndex = history.lastIndex
                        val researchGeneration = chatGeneration
                        persist()
                        input = ""
                        keyboard?.hide()

                        activeResearchCount += 1
                        researchScope.launch {
                            try {
                                val answer = research.search(researchTopic)
                                // Don't restore results after a conversation clear.
                                if (
                                    chatGeneration == researchGeneration &&
                                    placeholderIndex in history.indices &&
                                    history[placeholderIndex].role == "Astra" &&
                                    history[placeholderIndex].text == placeholder
                                ) {
                                    history[placeholderIndex] =
                                        ChatMessage("Astra", answer)
                                    persist()
                                }
                            } finally {
                                activeResearchCount = (activeResearchCount - 1).coerceAtLeast(0)
                            }
                        }
                        return
                    }

                    val result =
                        processor.process(
                            normalized,
                            notes,
                            tasks,
                            completed
                        )
                    dialogueAwaiting = dialogue.awaitingResponse

                    // Navigation commands are handled without writing a synthetic
                    // user message to a history that is about to be switched.
                    if (result.action == AssistantAction.NEW_CONVERSATION) {
                        startNewConversation()
                        keyboard?.hide()
                        return
                    }
                    if (result.action == AssistantAction.OPEN_CONVERSATIONS) {
                        showChatSwitcher = true
                        input = ""
                        keyboard?.hide()
                        return
                    }

                    // Native offline inference handles unsupported free-form requests.
                    // Actions and sensitive built-in outputs never enter the model path.
                    if (AstraOfflinePolicy.shouldUseModel(
                            assistantText = result.text,
                            sensitive = result.sensitive,
                            hasAction = result.action != AssistantAction.NONE
                        )
                    ) {
                        enqueueOffline(message, message)
                        return
                    }

                    if (!result.sensitive) {

                        history.add(
                            ChatMessage(
                                "You",
                                message
                            )
                        )
                    }

                    when (result.action) {

                        AssistantAction.CLEAR_CHAT -> {
                            showClearDialog = true
                        }

                        AssistantAction.NEW_CONVERSATION,
                        AssistantAction.OPEN_CONVERSATIONS -> Unit

                        AssistantAction.COPY_CHAT -> {

                            copyText(
                                exportConversation(
                                    history
                                )
                            )
                        }

                        AssistantAction.SHARE_CHAT -> {

                            shareText(
                                exportConversation(
                                    history
                                )
                            )
                        }

                        AssistantAction.OPEN_CHAT -> {
                            tab = 0
                        }

                        AssistantAction.OPEN_STUDY -> {
                            studySelectedId = null
                            studyOpenToken++
                            tab = 5
                        }

                        AssistantAction.OPEN_TASKS -> {
                            tab = 1
                        }

                        AssistantAction.OPEN_NOTES -> {
                            tab = 2
                        }

                        AssistantAction.OPEN_TOOLS -> {
                            tab = 3
                        }

                        AssistantAction.OPEN_SETTINGS -> {
                            tab = 4
                        }

                        AssistantAction.NONE -> Unit
                    }

                    if (
                        result.text.isNotBlank()
                    ) {

                        if (result.sensitive) {

                            copyText(result.text)

                            history.add(
                                ChatMessage(
                                    "Astra",
                                    "Sensitive output generated and copied. It was not saved to chat history."
                                )
                            )

                        } else {

                            history.add(
                                ChatMessage(
                                    "Astra",
                                    result.text
                                )
                            )

                            if (speakResponses) {

                                speak(
                                    result.text,
                                    localOnlyTts
                                )
                            }
                        }
                    }

                    while (
                        history.size > MAX_HISTORY
                    ) {
                        history.removeAt(0)
                    }

                    persist()

                    input = ""

                    keyboard?.hide()
                }

                // Feature-to-Chat handoffs are deliberate drafts, not commands.
                // No note, task or tool result is sent or saved until Send.
                fun discussFrom(source: AstraWorkspaceHandoff.Source, reference: String) {
                    val draft = AstraWorkspaceHandoff.draft(source, reference, input)
                    if (draft == null) {
                        Toast.makeText(
                            this@MainActivity,
                            "Finish or clear your current Chat draft before discussing this item.",
                            Toast.LENGTH_LONG
                        ).show()
                        return
                    }
                    input = draft
                    commandDeckExpanded = false
                    tab = 0
                }

                val systemSpeech =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts
                            .StartActivityForResult()
                    ) { result ->
                        // External system speech can return after biometric
                        // locking or a long background interval. Its words
                        // must never auto-send into an inaccessible workspace.
                        if (!AstraSpeechPrivacy.mayUseVoice(
                                speechForeground, secureLockEnabled, workspaceUnlocked
                            )
                        ) {
                            voiceError = "System speech result discarded because Astra is locked."
                        } else {
                            val words = result.data
                                ?.getStringArrayListExtra(
                                    RecognizerIntent.EXTRA_RESULTS
                                )
                                ?.firstOrNull()
                            if (!words.isNullOrBlank()) {
                                if (autoSendVoice) submit(words)
                                else input = words
                            }
                        }
                    }

                val exportBackupLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.CreateDocument("application/json")
                    ) { uri ->
                        if (uri != null) {
                            researchScope.launch {
                                try {
                                    withContext(Dispatchers.IO) {
                                        val backup = storage.exportBackup()
                                        val output = contentResolver.openOutputStream(uri)
                                            ?: throw IllegalStateException("Cannot write the selected file.")
                                        output.use {
                                            it.write(backup.toByteArray(Charsets.UTF_8))
                                        }
                                    }
                                    Toast.makeText(
                                        this@MainActivity,
                                        "Astra backup exported.",
                                        Toast.LENGTH_SHORT
                                    ).show()
                                } catch (error: Exception) {
                                    Toast.makeText(
                                        this@MainActivity,
                                        AstraPrivateError.forOwner(
                                            AstraPrivateError.Operation.BACKUP_EXPORT, error
                                        ),
                                        Toast.LENGTH_LONG
                                    ).show()
                                }
                            }
                        }
                    }

                val importBackupLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.OpenDocument()
                    ) { uri ->
                        if (uri != null) {
                            researchScope.launch {
                                try {
                                    pendingBackupRestore = withContext(Dispatchers.IO) {
                                        val source = contentResolver.openInputStream(uri)
                                            ?: throw IllegalStateException("Cannot open selected file.")
                                        val contents = source.use {
                                            AstraBackupCodec.readLimited(it)
                                        }
                                        AstraBackupCodec.parse(contents)
                                    }
                                } catch (error: Exception) {
                                    Toast.makeText(
                                        this@MainActivity,
                                        AstraPrivateError.forOwner(
                                            AstraPrivateError.Operation.BACKUP_READ, error
                                        ),
                                        Toast.LENGTH_LONG
                                    ).show()
                                }
                            }
                        }
                    }

                val linkLibraryFolderLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.OpenDocumentTree()
                    ) { selected ->
                        if (selected != null) {
                            try {
                                AstraFolderAccess.link(applicationContext, selected)
                                linkedLibraryFolder = true
                                folderImportStatus =
                                    "Folder connected. Astra remembers this read-only " +
                                    "authorization across phone restarts and signed updates."
                            } catch (failure: Exception) {
                                linkedLibraryFolder =
                                    AstraFolderAccess.linked(applicationContext)
                                folderImportStatus =
                                    AstraPrivateError.forOwner(
                                    AstraPrivateError.Operation.FOLDER_LINK, failure
                                )
                            }
                        }
                    }

                val allFilesPermissionLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.StartActivityForResult()
                    ) {
                        allFilesGranted = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
                            Environment.isExternalStorageManager()
                    }

                val importBookLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.OpenDocument()
                    ) { uri ->
                        if (uri != null && !bookImportRunning) {
                            bookImportRunning = true
                            bookImportStatus = "Importing selected book on this phone..."
                            researchScope.launch {
                                try {
                                    val imported = withContext(Dispatchers.IO) {
                                        val title = contentResolver.query(
                                            uri, arrayOf(OpenableColumns.DISPLAY_NAME),
                                            null, null, null
                                        )?.use { cursor ->
                                            if (cursor.moveToFirst())
                                                cursor.getString(0)
                                            else null
                                        } ?: uri.lastPathSegment ?: "unnamed.txt"
                                        val source = contentResolver.openInputStream(uri)
                                            ?: error("Could not open the selected book.")
                                        source.use { localBooks.importBook(title, it) }
                                    }
                                    importedBookCount = localBooks.listBooks().size
                                    bookImportStatus =
                                        "Indexed " + imported.chunks + " private passages from " +
                                            imported.title +
                                            (if (imported.truncated) " (partial index)." else ".")
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (error: Exception) {
                                    bookImportStatus = AstraPrivateError.forOwner(
                                        AstraPrivateError.Operation.BOOK_IMPORT, error
                                    )
                                } finally {
                                    bookImportRunning = false
                                }
                            }
                        }
                    }

                val importVocabularyLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.OpenDocument()
                    ) { uri ->
                        if (uri != null && !vocabularyImportRunning) {
                            val language = selectedVocabularyLanguage
                            vocabularyImportRunning = true
                            vocabularyImportStatus =
                                "Importing your " + language + " vocabulary on this phone..."
                            researchScope.launch {
                                try {
                                    val result = withContext(Dispatchers.IO) {
                                        val stream = contentResolver.openInputStream(uri)
                                            ?: error("Cannot read selected vocabulary document.")
                                        stream.use { vocabularyStore.importTsv(language, it) }
                                    }
                                    importedVocabularyCount =
                                        vocabularyStore.list(language).size
                                    vocabularyImportStatus =
                                        "Added " + result.added + " cards to " + language +
                                            "; " + result.alreadyPresent + " duplicates skipped. " +
                                            "Total user-added cards: " + result.totalCustomWords + "."
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (error: Exception) {
                                    vocabularyImportStatus =
                                        AstraPrivateError.forOwner(
                                            AstraPrivateError.Operation.VOCAB_IMPORT, error
                                        )
                                } finally {
                                    vocabularyImportRunning = false
                                }
                            }
                        }
                    }


                val exportVocabularyBundleLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.CreateDocument("text/tab-separated-values")
                    ) { uri ->
                        if (uri != null && !vocabularyImportRunning) {
                            vocabularyImportRunning = true
                            vocabularyImportStatus = "Exporting all locally imported language cards..."
                            researchScope.launch {
                                try {
                                    val cards = withContext(Dispatchers.IO) {
                                        val output = contentResolver.openOutputStream(uri)
                                            ?: error("Cannot write vocabulary backup.")
                                        output.use {
                                            AstraVocabularyBundle.export(vocabularyStore, it)
                                        }
                                    }
                                    vocabularyImportStatus =
                                        "Saved " + cards + " words across all nine languages. " +
                                        "Keep this TSV archive together with your JSON backup."
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (error: Exception) {
                                    vocabularyImportStatus = AstraPrivateError.forOwner(
                                        AstraPrivateError.Operation.VOCAB_EXPORT, error
                                    )
                                } finally {
                                    vocabularyImportRunning = false
                                }
                            }
                        }
                    }

                val restoreVocabularyBundleLauncher =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.OpenDocument()
                    ) { uri ->
                        if (uri != null && !vocabularyImportRunning) {
                            vocabularyImportRunning = true
                            vocabularyImportStatus = "Validating all language cards before restoring..."
                            researchScope.launch {
                                try {
                                    val restored = withContext(Dispatchers.IO) {
                                        val input = contentResolver.openInputStream(uri)
                                            ?: error("Cannot open vocabulary archive.")
                                        input.use {
                                            AstraVocabularyBundle.restore(vocabularyStore, it)
                                        }
                                    }
                                    importedVocabularyCount = withContext(Dispatchers.IO) {
                                        vocabularyStore.list(selectedVocabularyLanguage).size
                                    }
                                    vocabularyImportStatus =
                                        "Added " + restored.added + " vocabulary cards across " +
                                        restored.languages + " language decks; " +
                                        restored.skipped + " duplicates skipped. " +
                                        "Quiz progress and existing words were preserved."
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (error: Exception) {
                                    vocabularyImportStatus = AstraPrivateError.forOwner(
                                        AstraPrivateError.Operation.VOCAB_RESTORE, error
                                    )
                                } finally {
                                    vocabularyImportRunning = false
                                }
                            }
                        }
                    }

                if (confirmClearVocabulary) {
                    val language = selectedVocabularyLanguage
                    AlertDialog(
                        onDismissRequest = { confirmClearVocabulary = false },
                        title = { Text("Delete imported " + language + " words?") },
                        text = {
                            Text(
                                "Deletes only the extra vocabulary imported into Astra for " +
                                    language + ". Built-in lessons, the original documents " +
                                    "and other languages remain unchanged. " +
                                    "This cannot be undone in Astra."
                            )
                        },
                        confirmButton = {
                            TextButton(onClick = {
                                confirmClearVocabulary = false
                                researchScope.launch {
                                    try {
                                        withContext(Dispatchers.IO) {
                                            vocabularyStore.clear(language)
                                        }
                                        if (selectedVocabularyLanguage == language) {
                                            importedVocabularyCount = 0
                                        }
                                        vocabularyImportStatus =
                                            "Removed imported " + language +
                                                " vocabulary. Built-in cards were kept."
                                    } catch (error: Exception) {
                                        vocabularyImportStatus =
                                            AstraPrivateError.forOwner(
                                                AstraPrivateError.Operation.VOCAB_CLEAR, error
                                            )
                                    }
                                }
                            }) { Text("Delete custom words") }
                        },
                        dismissButton = {
                            TextButton(onClick = {
                                confirmClearVocabulary = false
                            }) { Text("Cancel") }
                        }
                    )
                }

                if (confirmClearBooks) {
                    AlertDialog(
                        onDismissRequest = { confirmClearBooks = false },
                        title = { Text("Remove imported books?") },
                        text = {
                            Text("Delete all locally imported book excerpts? This does not " +
                                "delete your original files in Downloads or other apps. " +
                                "This cannot be undone inside Astra.")
                        },
                        confirmButton = {
                            TextButton(onClick = {
                                confirmClearBooks = false
                                useBooksInChat = false
                                storage.setBoolean("astra_use_books_in_chat", false)
                                onDeviceBrain.requestGenerationStop()
                                offlineJob?.cancel()
                                researchScope.launch {
                                    try {
                                        withContext(Dispatchers.IO) { localBooks.clear() }
                                        importedBookCount = 0
                                        bookImportStatus = "Private book library cleared."
                                    } catch (error: Exception) {
                                        bookImportStatus = AstraPrivateError.forOwner(
                                            AstraPrivateError.Operation.BOOK_CLEAR, error
                                        )
                                    }
                                }
                            }) { Text("Delete imported books") }
                        },
                        dismissButton = {
                            TextButton(onClick = { confirmClearBooks = false }) {
                                Text("Cancel")
                            }
                        }
                    )
                }

                val microphonePermission =
                    rememberLauncherForActivityResult(
                        ActivityResultContracts.RequestPermission()
                    ) { granted ->

                        if (granted) {

                            initializeRecognizer()

                            pendingVoiceStart?.invoke()

                        } else {

                            voiceError =
                                "Microphone permission denied."
                        }

                        pendingVoiceStart = null
                    }

                fun launchSystemSpeech() {
                    try {
                        val intent = Intent(
                            RecognizerIntent.ACTION_RECOGNIZE_SPEECH
                        ).apply {
                            putExtra(
                                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
                            )
                            putExtra(
                                RecognizerIntent.EXTRA_PREFER_OFFLINE,
                                true
                            )
                            putExtra(
                                RecognizerIntent.EXTRA_LANGUAGE,
                                speechLanguage.tag
                            )
                        }
                        systemSpeech.launch(intent)
                    } catch (_: Exception) {
                        voiceError =
                            "No compatible system speech service is installed."
                    }
                }

                fun startVoice() {
                    voiceError = ""

                    val resultCallback: (String) -> Unit = { words ->
                        if (autoSendVoice) {
                            submit(words)
                        } else {
                            input = words
                        }
                    }

                    val errorCallback: (String) -> Unit = { message ->
                        voiceError = message
                    }

                    val unsupportedFallback: (() -> Unit)? =
                        if (allowSystemSpeech) {
                            { launchSystemSpeech() }
                        } else {
                            null
                        }

                    if (
                        checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
                        PackageManager.PERMISSION_GRANTED
                    ) {
                        pendingVoiceStart = {
                            startRecognition(
                                resultCallback,
                                errorCallback,
                                speechLanguage.tag,
                                unsupportedFallback
                            )
                        }
                        microphonePermission.launch(
                            Manifest.permission.RECORD_AUDIO
                        )
                        return
                    }

                    if (recognitionAvailable) {
                        startRecognition(
                            resultCallback,
                            errorCallback,
                            speechLanguage.tag,
                            unsupportedFallback
                        )
                    } else if (allowSystemSpeech) {
                        launchSystemSpeech()
                    } else {
                        voiceError =
                            "On-device speech recognition is unavailable. Enable system fallback or install a compatible offline speech model."
                    }
                }

                // A drag is a clear signal that the reader wants to inspect
                // earlier text. Reaching the end re-enables automatic following.
                // Observe scroll layout in a flow rather than triggering a full
                // chat recomposition for every pixel of a user gesture.
                LaunchedEffect(scroll, userDraggingChat, chatGeneration) {
                    snapshotFlow { scroll.canScrollForward }.collect { canScrollForward ->
                        followNewest = AstraChatViewport.nextFollowState(
                            wasFollowing = followNewest,
                            userDragging = userDraggingChat,
                            canScrollForward = canScrollForward
                        )
                    }
                }

                LaunchedEffect(
                    history.size,
                    history.lastOrNull()?.text,
                    tab,
                    followNewest
                ) {
                    if (tab == 0 && followNewest && history.isNotEmpty()) {
                        // Avoid animating on every streamed token batch. Jump
                        // only when the user is following the latest answer.
                        scroll.scrollToItem(history.lastIndex)
                        // A long last bubble can exceed the viewport height.
                        // Scroll down to the bottom of that bubble as well.
                        val last = scroll.layoutInfo.visibleItemsInfo
                            .firstOrNull { it.index == history.lastIndex }
                        if (last != null) {
                            val remaining = (last.offset + last.size -
                                scroll.layoutInfo.viewportEndOffset).coerceAtLeast(0)
                            if (remaining > 0) scroll.scrollBy(remaining.toFloat())
                        }
                    }
                }

                // Private cross-chat recall is user-initiated, never a
                // background upload or silent model-memory injection.
                if (showMemorySearch) {
                    AlertDialog(
                        onDismissRequest = { showMemorySearch = false },
                        title = { Text("Search your private memory") },
                        text = {
                            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text(
                                    "Recall exact excerpts, or ask the on-device AI to " +
                                        "interpret matching evidence. Both run locally. " +
                                        "AI interpretations can be wrong, so original " +
                                        "source excerpts are always attached.",
                                    style = MaterialTheme.typography.bodySmall
                                )
                                OutlinedTextField(
                                    value = memorySearchQuery,
                                    onValueChange = { memorySearchQuery = it.take(130) },
                                    label = { Text("Recall a topic") },
                                    placeholder = { Text("e.g. bond duration") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }
                        },
                        confirmButton = {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                TextButton(
                                    enabled = memorySearchQuery.trim().length >= 2,
                                    onClick = {
                                        val query = memorySearchQuery.trim()
                                        showMemorySearch = false
                                        tab = 0
                                        submit("recall " + query)
                                    }
                                ) {
                                    Text("Find sources")
                                }
                                TextButton(
                                    enabled = memorySearchQuery.trim().length >= 3,
                                    onClick = {
                                        val query = memorySearchQuery.trim()
                                        showMemorySearch = false
                                        tab = 0
                                        submit("ask my memory " + query)
                                    }
                                ) {
                                    Text("Ask with evidence")
                                }
                            }
                        },
                        dismissButton = {
                            TextButton(onClick = { showMemorySearch = false }) {
                                Text("Cancel")
                            }
                        }
                    )
                }

                // Hidden until requested: the chat retains its full-height layout.
                if (showFindInChat) {
                    val foundIndices = AstraMessageSearch.find(
                        history.map { it.text }, findInChatQuery
                    )
                    AlertDialog(
                        onDismissRequest = { showFindInChat = false },
                        title = { Text("Find in current chat") },
                        text = {
                            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                OutlinedTextField(
                                    value = findInChatQuery,
                                    onValueChange = { findInChatQuery = it.take(150) },
                                    label = { Text("Search messages") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth()
                                )
                                if (findInChatQuery.isBlank()) {
                                    Text(
                                        "Search this conversation on your device.",
                                        style = MaterialTheme.typography.bodySmall
                                    )
                                } else {
                                    Text(
                                        if (foundIndices.isEmpty()) "No matching messages"
                                        else foundIndices.size.toString() + " matching messages",
                                        style = MaterialTheme.typography.labelMedium
                                    )
                                    if (foundIndices.isNotEmpty()) {
                                        LazyColumn(
                                            modifier = Modifier.heightIn(max = 360.dp),
                                            verticalArrangement = Arrangement.spacedBy(4.dp)
                                        ) {
                                            itemsIndexed(foundIndices.take(40)) { _, messageIndex ->
                                                TextButton(
                                                    modifier = Modifier.fillMaxWidth(),
                                                    onClick = {
                                                        showFindInChat = false
                                                        // Search jumps are intentional; don't snap
                                                        // back to the newest reply as tokens arrive.
                                                        followNewest = false
                                                        researchScope.launch {
                                                            scroll.animateScrollToItem(messageIndex)
                                                        }
                                                    }
                                                ) {
                                                    Column(
                                                        modifier = Modifier.fillMaxWidth(),
                                                        horizontalAlignment = Alignment.Start
                                                    ) {
                                                        Text(
                                                            (messageIndex + 1).toString() +
                                                                " · " + history[messageIndex].role,
                                                            style = MaterialTheme.typography.labelSmall
                                                        )
                                                        Text(
                                                            AstraMessageSearch.excerpt(
                                                                history[messageIndex].text,
                                                                findInChatQuery
                                                            ),
                                                            maxLines = 3,
                                                            overflow = TextOverflow.Ellipsis
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                        if (foundIndices.size > 40) {
                                            Text(
                                                "Showing the first 40 matches. Refine your search to see more.",
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                        }
                                    }
                                }
                            }
                        },
                        confirmButton = {
                            TextButton(onClick = { showFindInChat = false }) {
                                Text("Close")
                            }
                        }
                    )
                }

                val restoreToConfirm = pendingBackupRestore
                if (restoreToConfirm != null) {
                    AlertDialog(
                        onDismissRequest = { pendingBackupRestore = null },
                        title = { Text("Restore Astra data?") },
                        text = {
                            Text(
                                restoreToConfirm.preview() +
                                "\n\nRestoring replaces existing saved chat, notes, tasks, habits, " +
                                "shopping lists and preferences. This action cannot be undone. " +
                                "Ensure the source file is trustworthy."
                            )
                        },
                        confirmButton = {
                            TextButton(
                                onClick = {
                                    pendingBackupRestore = null
                                    interruptOfflineForTransition()
                                    researchScope.launch {
                                        try {
                                            withContext(Dispatchers.IO) {
                                                storage.restoreBackup(restoreToConfirm)
                                            }
                                            archivedChats.clear()
                                            archivedChats.addAll(storage.loadArchivedChats())
                                            activeChatTitle = storage.getString(
                                                "astra_active_chat_title", ""
                                            )
                                            history.clear()
                                            history.addAll(storage.loadHistory())
                                            if (history.isEmpty()) {
                                                history.add(ChatMessage("Astra", WELCOME))
                                            }
                                            notes.clear()
                                            notes.addAll(storage.loadNotes())
                                            tasks.clear()
                                            tasks.addAll(storage.loadTasks())
                                            completed.clear()
                                            completed.addAll(storage.loadCompletedTasks())
                                            autoSendVoice = storage.getBoolean("auto_send_voice")
                                            speakResponses = storage.getBoolean("speak_responses")
                                            localOnlyTts = storage.getBoolean("local_only_tts", true)
                                            allowSystemSpeech = storage.getBoolean("allow_system_speech")
                                            speechLanguage = SpeechLanguage.fromTag(
                                                storage.getString("speech_language", "en-US")
                                            )
                                            chatGeneration++
                                            dialogue.reset()
                    workflowSession.reset()
                                            dialogueAwaiting = false
                                            tab = 4
                                            Toast.makeText(
                                                this@MainActivity,
                                                "Astra data restored.",
                                                Toast.LENGTH_LONG
                                            ).show()
                                        } catch (error: Exception) {
                                            Toast.makeText(
                                                this@MainActivity,
                                                AstraPrivateError.forOwner(
                                                    AstraPrivateError.Operation.BACKUP_RESTORE, error
                                                ),
                                                Toast.LENGTH_LONG
                                            ).show()
                                        }
                                    }
                                }
                            ) { Text("Restore data") }
                        },
                        dismissButton = {
                            TextButton(
                                onClick = { pendingBackupRestore = null }
                            ) { Text("Cancel") }
                        }
                    )
                }

                if (showArchiveFullDialog) {
                    AlertDialog(
                        onDismissRequest = { showArchiveFullDialog = false },
                        title = { Text("Conversation archive is full") },
                        text = {
                            Text(
                                "You have ${AstraChatArchive.MAX_CHATS} saved conversations. " +
                                "Astra will not delete older chats automatically. " +
                                "Export a manual backup and delete an unwanted saved " +
                                "conversation to make room, or switch to an existing one."
                            )
                        },
                        confirmButton = {
                            TextButton(
                                onClick = {
                                    showArchiveFullDialog = false
                                    chatSearchQuery = ""
                                    showChatSwitcher = true
                                }
                            ) { Text("Manage conversations") }
                        },
                        dismissButton = {
                            TextButton(
                                onClick = { showArchiveFullDialog = false }
                            ) { Text("Stay here") }
                        }
                    )
                }

                if (showChatSwitcher) {
                    AlertDialog(
                        onDismissRequest = { showChatSwitcher = false },
                        title = { Text("Conversations") },
                        text = {
                            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            "CURRENT CHAT",
                                            style = MaterialTheme.typography.labelSmall
                                        )
                                        Text(
                                            activeChatTitle.ifBlank {
                                                history.firstOrNull {
                                                    it.role == "You"
                                                }?.text?.take(55) ?: "New conversation"
                                            },
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                    }
                                    TextButton(
                                        onClick = {
                                            renameActiveChat = true
                                            renameChatDraft = activeChatTitle.ifBlank {
                                                history.firstOrNull {
                                                    it.role == "You"
                                                }?.text?.take(55) ?: "New conversation"
                                            }
                                            returnToChatLibrary = true
                                            showChatSwitcher = false
                                        }
                                    ) { Text("Rename") }
                                }
                                OutlinedButton(
                                    onClick = {
                                        showChatSwitcher = false
                                        chatSearchQuery = ""
                                        startNewConversation()
                                    },
                                    modifier = Modifier.fillMaxWidth()
                                ) { Text("＋ New conversation") }
                                OutlinedTextField(
                                    value = chatSearchQuery,
                                    onValueChange = { chatSearchQuery = it.take(100) },
                                    label = { Text("Search saved conversations") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth()
                                )
                                val visibleChats = AstraChatLibrary.searchWithPreview(
                                    archivedChats.toList(),
                                    chatSearchQuery
                                )
                                Text(
                                    "${visibleChats.size} saved conversation(s)",
                                    style = MaterialTheme.typography.labelSmall
                                )
                                Column(
                                    modifier = Modifier.heightIn(max = 300.dp)
                                        .verticalScroll(rememberScrollState())
                                ) {
                                    if (visibleChats.isEmpty()) {
                                        Text(
                                            if (archivedChats.isEmpty()) {
                                                "No previous conversations yet."
                                            } else {
                                                "No saved conversations match your search."
                                            }
                                        )
                                    }
                                    visibleChats.forEach { hit ->
                                        val chat = hit.chat
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            TextButton(
                                                onClick = {
                                                    showChatSwitcher = false
                                                    switchToConversation(chat)
                                                },
                                                modifier = Modifier.weight(1f)
                                            ) {
                                                Column(
                                                    modifier = Modifier.fillMaxWidth()
                                                ) {
                                                    Text(
                                                        chat.title.ifBlank {
                                                            "Conversation"
                                                        },
                                                        maxLines = 2,
                                                        overflow = TextOverflow.Ellipsis
                                                    )
                                                    Text(
                                                        "${chat.messages.size} messages",
                                                        style = MaterialTheme.typography.labelSmall
                                                    )
                                                    if (hit.snippet != null) {
                                                        Text(
                                                            hit.snippet,
                                                            style = MaterialTheme.typography.bodySmall,
                                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                            maxLines = 2,
                                                            overflow = TextOverflow.Ellipsis
                                                        )
                                                    }
                                                }
                                            }
                                            IconButton(
                                                onClick = {
                                                    renameArchivedChatId = chat.id
                                                    renameChatDraft = chat.title
                                                    returnToChatLibrary = true
                                                    showChatSwitcher = false
                                                },
                                                modifier = Modifier.semantics {
                                                    contentDescription =
                                                        "Rename ${chat.title}"
                                                }
                                            ) { Text("✎") }
                                            IconButton(
                                                onClick = {
                                                    deleteChatId = chat.id
                                                    showChatSwitcher = false
                                                },
                                                modifier = Modifier.semantics {
                                                    contentDescription =
                                                        "Delete ${chat.title}"
                                                }
                                            ) { Text("×") }
                                        }
                                    }
                                }
                            }
                        },
                        confirmButton = {
                            TextButton(onClick = { showChatSwitcher = false }) {
                                Text("Close")
                            }
                        }
                    )
                }

                if (renameActiveChat || renameArchivedChatId != null) {
                    AlertDialog(
                        onDismissRequest = {
                            renameActiveChat = false
                            renameArchivedChatId = null
                            if (returnToChatLibrary) showChatSwitcher = true
                            returnToChatLibrary = false
                        },
                        title = { Text("Rename conversation") },
                        text = {
                            OutlinedTextField(
                                value = renameChatDraft,
                                onValueChange = { renameChatDraft = it.take(100) },
                                label = { Text("Conversation title") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                        },
                        confirmButton = {
                            TextButton(
                                enabled = renameChatDraft.isNotBlank(),
                                onClick = {
                                    val title = AstraChatLibrary.title(renameChatDraft)
                                    if (title.isNotBlank()) {
                                        if (renameActiveChat) {
                                            activeChatTitle = title
                                            storage.setString(
                                                "astra_active_chat_title", title
                                            )
                                        } else {
                                            val id = renameArchivedChatId
                                            if (id != null) {
                                                val updated = AstraChatLibrary.rename(
                                                    archivedChats.toList(), id, title
                                                )
                                                storage.saveArchivedChats(updated)
                                                archivedChats.clear()
                                                archivedChats.addAll(updated)
                                            }
                                        }
                                    }
                                    renameActiveChat = false
                                    renameArchivedChatId = null
                                    if (returnToChatLibrary) showChatSwitcher = true
                                    returnToChatLibrary = false
                                }
                            ) { Text("Save") }
                        },
                        dismissButton = {
                            TextButton(
                                onClick = {
                                    renameActiveChat = false
                                    renameArchivedChatId = null
                                    if (returnToChatLibrary) showChatSwitcher = true
                                    returnToChatLibrary = false
                                }
                            ) { Text("Cancel") }
                        }
                    )
                }

                val deleteChat = archivedChats.firstOrNull {
                    it.id == deleteChatId
                }
                if (deleteChatId != null) {
                    AlertDialog(
                        onDismissRequest = {
                            deleteChatId = null
                            showChatSwitcher = true
                        },
                        title = { Text("Delete saved conversation?") },
                        text = {
                            Text(
                                "Delete \"${deleteChat?.title ?: "Conversation"}\" and " +
                                    "all its saved messages? This cannot be undone."
                            )
                        },
                        confirmButton = {
                            TextButton(
                                onClick = {
                                    val id = deleteChatId
                                    if (id != null) {
                                        val updated = AstraChatLibrary.delete(
                                            archivedChats.toList(), id
                                        )
                                        storage.saveArchivedChats(updated)
                                        archivedChats.clear()
                                        archivedChats.addAll(updated)
                                    }
                                    deleteChatId = null
                                    showChatSwitcher = true
                                }
                            ) { Text("Delete") }
                        },
                        dismissButton = {
                            TextButton(
                                onClick = {
                                    deleteChatId = null
                                    showChatSwitcher = true
                                }
                            ) { Text("Cancel") }
                        }
                    )
                }

                if (showClearDialog) {

                    AlertDialog(
                        onDismissRequest = {
                            showClearDialog = false
                        },
                        title = {
                            Text("Clear conversation?")
                        },
                        text = {
                            Text(
                                "This permanently deletes saved chat history."
                            )
                        },
                        confirmButton = {

                            TextButton(
                                onClick = {
                                    interruptOfflineForTransition()
                                    history.clear()

                                    history.add(
                                        ChatMessage(
                                            "Astra",
                                            WELCOME
                                        )
                                    )
                                    activeChatTitle = ""
                                    storage.setString("astra_active_chat_title", "")

                                    persist()

                                    chatGeneration++
                                    dialogue.reset()
                    workflowSession.reset()
                                    dialogueAwaiting = false
                                    showClearDialog = false
                                }
                            ) {
                                Text("Clear")
                            }
                        },
                        dismissButton = {

                            TextButton(
                                onClick = {
                                    showClearDialog = false
                                }
                            ) {
                                Text("Cancel")
                            }
                        }
                    )
                }

                selectedMessage?.let { message ->

                    AlertDialog(
                        onDismissRequest = {
                            selectedMessage = null
                        },
                        title = {
                            Text("Message options")
                        },
                        text = {
                            Column {
                                Text(
                                    message.text,
                                    maxLines = 7,
                                    overflow = TextOverflow.Ellipsis
                                )
                                Spacer(Modifier.height(8.dp))
                                TextButton(
                                    onClick = {
                                        messageToSaveAsNote = message
                                        selectedMessage = null
                                    }
                                ) {
                                    Text("Save message to Notes")
                                }
                            }
                        },
                        confirmButton = {

                            TextButton(
                                onClick = {

                                    copyText(message.text)

                                    selectedMessage = null
                                }
                            ) {
                                Text("Copy")
                            }
                        },
                        dismissButton = {

                            TextButton(
                                onClick = {

                                    selectedMessage = null

                                    shareText(message.text)
                                }
                            ) {
                                Text("Share")
                            }
                        }
                    )
                }

                // Saving a chat message requires a second explicit action.
                // Generated model text is marked as unverified in the saved note.
                val noteSource = messageToSaveAsNote
                if (noteSource != null) {
                    val candidate = AstraWorkspaceHandoff.noteFromChat(
                        noteSource.role, noteSource.text
                    )
                    AlertDialog(
                        onDismissRequest = { messageToSaveAsNote = null },
                        title = { Text("Save this message as a note?") },
                        text = {
                            Text(
                                "This creates a private local note; it will not change " +
                                    "the conversation or send anything online.\n\n" +
                                    (candidate?.take(260) ?: "This message cannot be saved.") +
                                    if (candidate != null && candidate.length > 260) "…" else ""
                            )
                        },
                        confirmButton = {
                            TextButton(
                                enabled = candidate != null,
                                onClick = {
                                    if (candidate != null) {
                                        notes.add(candidate)
                                        persist()
                                        tab = 2
                                    }
                                    messageToSaveAsNote = null
                                }
                            ) {
                                Text("Save to Notes")
                            }
                        },
                        dismissButton = {
                            TextButton(onClick = { messageToSaveAsNote = null }) {
                                Text("Cancel")
                            }
                        }
                    )
                }

                if (editingNoteIndex >= 0) {

                    AlertDialog(
                        onDismissRequest = {
                            editingNoteIndex = -1
                        },
                        title = {
                            Text("Edit note")
                        },
                        text = {

                            OutlinedTextField(
                                value = editingNoteText,
                                onValueChange = {
                                    editingNoteText = it
                                },
                                label = {
                                    Text("Note")
                                }
                            )
                        },
                        confirmButton = {

                            TextButton(
                                onClick = {

                                    val index =
                                        editingNoteIndex

                                    if (
                                        index in notes.indices &&
                                        editingNoteText.isNotBlank()
                                    ) {

                                        notes[index] =
                                            editingNoteText.trim()

                                        persist()
                                    }

                                    editingNoteIndex = -1
                                }
                            ) {
                                Text("Save")
                            }
                        },
                        dismissButton = {

                            TextButton(
                                onClick = {
                                    editingNoteIndex = -1
                                }
                            ) {
                                Text("Cancel")
                            }
                        }
                    )
                }

                if (deleteNoteIndex >= 0) {

                    AlertDialog(
                        onDismissRequest = {
                            deleteNoteIndex = -1
                        },
                        title = {
                            Text("Delete note?")
                        },
                        text = {
                            Text(
                                "This cannot be undone."
                            )
                        },
                        confirmButton = {

                            TextButton(
                                onClick = {

                                    if (
                                        deleteNoteIndex in notes.indices
                                    ) {

                                        notes.removeAt(
                                            deleteNoteIndex
                                        )

                                        persist()
                                    }

                                    deleteNoteIndex = -1
                                }
                            ) {
                                Text("Delete")
                            }
                        },
                        dismissButton = {

                            TextButton(
                                onClick = {
                                    deleteNoteIndex = -1
                                }
                            ) {
                                Text("Cancel")
                            }
                        }
                    )
                }

                if (confirmOneTimeModelDownload) {
                    AlertDialog(
                        onDismissRequest = { confirmOneTimeModelDownload = false },
                        title = { Text("Download free offline AI model?") },
                        text = {
                            Text(
                                "Qwen3 1.7B requires a one-time download of about " +
                                    "1.28 GB. Use Wi-Fi to avoid mobile data charges. " +
                                    "The download is resumable, verified with SHA-256, " +
                                    "and stays on your phone. Afterwards, inference " +
                                    "is entirely offline; there is no subscription."
                            )
                        },
                        dismissButton = {
                            TextButton(onClick = {
                                confirmOneTimeModelDownload = false
                            }) { Text("Cancel") }
                        },
                        confirmButton = {
                            TextButton(onClick = {
                                confirmOneTimeModelDownload = false
                                if (!modelImportRunning &&
                                    offlineJob == null &&
                                    !offlineModelTestRunning
                                ) {
                                    modelImportRunning = true
                                    modelImportStatus =
                                        "Downloading free offline model; progress is saved..."
                                    modelDownloadJob = researchScope.launch {
                                        try {
                                            val count = AstraModelDownload.download(
                                                applicationContext
                                            ) { received, expected ->
                                                withContext(Dispatchers.Main.immediate) {
                                                    modelImportStatus =
                                                        "Downloading Qwen3 1.7B: " +
                                                            (received / 1048576L) + " / " +
                                                            (expected / 1048576L) +
                                                            " MiB · resumable"
                                                }
                                            }
                                            // SHA-256 proves the downloaded file's
                                            // integrity, not that JNI has loaded
                                            // it or produced tokens on this phone.
                                            // Persist the owner-safe result so an
                                            // Activity recreation retains it.
                                            updateModelImportStatus(
                                                AstraModelImportCoordinator.verifiedFileMessage(count),
                                                "verified"
                                            )
                                        } catch (cancel: CancellationException) {
                                            modelImportStatus =
                                                "Download paused. Tap Get free model " +
                                                    "again to resume from saved bytes."
                                            throw cancel
                                        } catch (error: Exception) {
                                            modelImportStatus =
                                                "Download interrupted: " +
                                                    AstraDownloadFailureMessage.forOwner(error) +
                                                    " Tap Get free model to retry."
                                        } finally {
                                            modelImportRunning = false
                                            modelDownloadJob = null
                                        }
                                    }
                                }
                            }) {
                                Text("Download once")
                            }
                        }
                    )
                }

                Scaffold(
                    modifier = Modifier.background(
                        androidx.compose.ui.graphics.Brush.verticalGradient(
                            listOf(
                                AstraAurora.background,
                                AstraAurora.night,
                                AstraAurora.background
                            )
                        )
                    ),
                    containerColor = Color.Transparent,

                    topBar = {

                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .statusBarsPadding()
                                .padding(
                                    horizontal = 14.dp,
                                    vertical = 4.dp
                                ),
                            verticalAlignment =
                                Alignment.CenterVertically,
                            horizontalArrangement =
                                Arrangement.SpaceBetween
                        ) {

                            Box {
                                Box(
                                    modifier = Modifier
                                        .heightIn(min = 48.dp)
                                        .semantics { contentDescription = "Open Astra navigation and chat options" }
                                        .clickable { navigationPopupOpen = true },
                                    contentAlignment = Alignment.CenterStart
                                ) {
                                    AstraBrand(
                                        listening = listening,
                                        thinking = offlineJob != null
                                    )
                                }
                                AstraNavigationTray(
                                    expanded = navigationPopupOpen,
                                    selectedTab = tab,
                                    canReadLastReply = history.any { it.role == "Astra" },
                                    missionControlExpanded = commandDeckExpanded,
                                    onDismiss = { navigationPopupOpen = false },
                                    onNavigate = { index ->
                                        if (index == 5) {
                                            // Explicit Study navigation starts at the catalog;
                                            // the Continue Study shortcut keeps a course.
                                            studySelectedId = null
                                            studyOpenToken++
                                        }
                                        tab = index
                                        navigationPopupOpen = false
                                    },
                                    onAction = { action ->
                                        navigationPopupOpen = false
                                        when (action) {
                                            AstraTrayAction.FIND_IN_CHAT -> {
                                                findInChatQuery = ""
                                                showFindInChat = true
                                            }
                                            AstraTrayAction.MEMORY_SEARCH -> {
                                                memorySearchQuery = ""
                                                showMemorySearch = true
                                            }
                                            AstraTrayAction.COPY_CHAT -> {
                                                copyText(exportConversation(history))
                                            }
                                            AstraTrayAction.SHARE_CHAT -> {
                                                shareText(exportConversation(history))
                                            }
                                            AstraTrayAction.NEW_CONVERSATION -> {
                                                startNewConversation()
                                            }
                                            AstraTrayAction.CONVERSATIONS -> {
                                                chatSearchQuery = ""
                                                showChatSwitcher = true
                                            }
                                            AstraTrayAction.RENAME_CHAT -> {
                                                renameActiveChat = true
                                                renameChatDraft = activeChatTitle.ifBlank {
                                                    history.firstOrNull {
                                                        it.role == "You"
                                                    }?.text?.take(55) ?: "New conversation"
                                                }
                                                returnToChatLibrary = false
                                            }
                                            AstraTrayAction.MISSION_CONTROL -> {
                                                commandDeckExpanded = !commandDeckExpanded
                                            }
                                            AstraTrayAction.READ_LAST_REPLY -> {
                                                val last = history.lastOrNull {
                                                    it.role == "Astra"
                                                }?.text.orEmpty()
                                                if (last.isNotBlank()) speak(last, localOnlyTts)
                                            }
                                            AstraTrayAction.CLEAR_CHAT -> {
                                                showClearDialog = true
                                            }
                                        }
                                    }
                                )
                            }

                            // Visible build identification makes old APKs unmistakable.
                            // This is a label, never a second navigation control.
                            Text(
                                text = "●  LOCAL  ·  v" + ASTRA_VERSION,
                                style = MaterialTheme.typography.labelSmall,
                                color = AstraAurora.mint,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier
                                    .background(AstraAurora.raised, RoundedCornerShape(50))
                                    .padding(horizontal = 9.dp, vertical = 7.dp)
                            )

                        }
                    }

                ) { padding ->

                    Column(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(padding)
                            .animateContentSize(animationSpec = tween(220))
                            .padding(
                                horizontal = 14.dp
                            )
                    ) {

                        when (tab) {

                            // ========================================
                            // CHAT
                            // ========================================

                            0 -> {

                                // File picker may have triggered app-lock/recomposition:
                                // the import outcome is always visible from chat too.
                                // The Status view in Settings retains full details.
                                if (modelImportStatus.isNotBlank()) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(top = 9.dp)
                                            .background(
                                                AstraAurora.raised,
                                                RoundedCornerShape(18.dp)
                                            )
                                            .padding(start = 12.dp, end = 5.dp, top = 7.dp, bottom = 7.dp),
                                        verticalAlignment = Alignment.CenterVertically
                                    ) {
                                        Text(
                                            modelImportStatus,
                                            modifier = Modifier.weight(1f),
                                            style = MaterialTheme.typography.bodySmall,
                                            color = if (modelImportStatus.contains("FAILED") ||
                                                modelImportStatus.contains("interrupted", true))
                                                MaterialTheme.colorScheme.error
                                            else AstraAurora.ink,
                                            maxLines = 3,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                        TextButton(onClick = { tab = 4 }) {
                                            Text("Model setup")
                                        }
                                        if (!modelImportRunning) {
                                            TextButton(onClick = {
                                                updateModelImportStatus("", "idle")
                                            }) {
                                                Text("×")
                                            }
                                        }
                                    }
                                }

                                // Dashboard is on demand to maximize chat space.
                                AnimatedVisibility(
                                    visible = commandDeckExpanded && offlineJob == null,
                                    enter = expandVertically(animationSpec = tween(240)) +
                                        androidx.compose.animation.fadeIn(animationSpec = tween(180)),
                                    exit = shrinkVertically(animationSpec = tween(190)) +
                                        androidx.compose.animation.fadeOut(animationSpec = tween(130))
                                ) {
                                    AstraCommandDeck(
                                        listening = listening,
                                        researching = activeResearchCount > 0,
                                        openTasks = tasks.size,
                                        completedTasks = completed.size,
                                        storedNotes = notes.size,
                                        awaitingReply = dialogueAwaiting,
                                        expanded = true,
                                        onExpandedChange = { commandDeckExpanded = it },
                                        onCommand = { command -> submit(command) }
                                    )
    
                                }

                                LazyColumn(
                                    modifier =
                                        Modifier.weight(1f),
                                    state = scroll,
                                    verticalArrangement =
                                        Arrangement.spacedBy(9.dp),
                                    contentPadding =
                                        PaddingValues(
                                            vertical = 12.dp
                                        )
                                ) {
                                    // A small interactive landing surface is shown only
                                    // before the first user turn. Ongoing chats keep
                                    // the full-height transcript and input area.
                                    val showWelcome = AstraWelcomePolicy.show(history.map { it.role })
                                    if (showWelcome) {
                                        item(key = "astra-welcome") {
                                            AstraWelcomePanel(
                                                onOpenNavigation = {
                                                    navigationPopupOpen = true
                                                },
                                                onOpenStudy = {
                                                    studySelectedId = null
                                                    studyOpenToken++
                                                    tab = 5
                                                },
                                                onCommand = { command -> submit(command) }
                                            )
                                        }
                                    }

                                    itemsIndexed(
                                        history.filterNot { message ->
                                            AstraWelcomePolicy.hideInitialGreeting(
                                                showWelcome, message.role, message.text
                                            )
                                        }
                                    ) { _, message ->

                                        MessageBubble(
                                            message = message,
                                            onLongPress = {

                                                selectedMessage =
                                                    message
                                            }
                                        )
                                    }
                                }

                                // This appears only after the reader scrolls
                                // away; it does not consume permanent chat space.
                                if (AstraChatViewport.showReturnToLatest(
                                        followNewest, scroll.canScrollForward
                                    )
                                ) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.Center
                                    ) {
                                        TextButton(
                                            onClick = { followNewest = true },
                                            modifier = Modifier.semantics {
                                                contentDescription = "Jump to latest message"
                                            }
                                        ) {
                                            Text("↓  Latest messages")
                                        }
                                    }
                                }

                                if (
                                    voiceError.isNotBlank()
                                ) {

                                    Text(
                                        voiceError,
                                        color =
                                            MaterialTheme.colorScheme.error,
                                        style =
                                            MaterialTheme.typography.bodySmall
                                    )
                                }

                                // A failed or stopped local generation can be retried in
                                // place. The original user text is preserved and routed
                                // through submit again (including grounded-memory prompts).
                                val retryQuestion = AstraResponseRetry.eligibleQuestion(
                                    history.takeLast(2).map {
                                        AstraResponseRetry.Message(it.role, it.text)
                                    },
                                    offlineJob != null || modelImportRunning ||
                                        offlineModelTestRunning
                                )
                                if (retryQuestion != null) {
                                    TextButton(
                                        onClick = {
                                            val draft = input
                                            // Remove only the exact tail validated above.
                                            val stillEligible = AstraResponseRetry.eligibleQuestion(
                                                history.takeLast(2).map {
                                                    AstraResponseRetry.Message(it.role, it.text)
                                                },
                                                offlineJob != null || modelImportRunning ||
                                                    offlineModelTestRunning
                                            )
                                            if (stillEligible == retryQuestion &&
                                                history.size >= 2) {
                                                history.removeAt(history.lastIndex)
                                                history.removeAt(history.lastIndex)
                                                persist()
                                                submit(retryQuestion)
                                                input = draft
                                            }
                                        },
                                        modifier = Modifier.semantics {
                                            contentDescription = "Retry last interrupted offline answer"
                                        }
                                    ) {
                                        Text("↻ Retry last response")
                                    }
                                }

                                // Return directly to the subject that launched a lesson.
                                // No synthetic chat turn or duplicate lesson is generated.
                                val continuingSubject = AstraStudyCatalog.find(studySelectedId)
                                if (continuingSubject != null) {
                                    TextButton(
                                        onClick = { tab = 5 },
                                        modifier = Modifier.semantics {
                                            contentDescription =
                                                "Continue studying " + continuingSubject.title
                                        }
                                    ) {
                                        Text("↶ Continue " + continuingSubject.title)
                                    }
                                }
                                // Discussions launched from Tasks, Notes,
                                // Tools, Settings or Study are two-way. This
                                // lightweight link follows the same actual
                                // history as Android Back, without copying a
                                // note/task or duplicating a model response.
                                val origin = previousScreen?.takeIf {
                                    it.tab in 1..5 &&
                                        !(it.tab == 5 && continuingSubject != null)
                                }
                                if (origin != null) {
                                    val destination = AstraTabBackPolicy.destinationLabel(
                                        origin.tab
                                    )
                                    if (destination != null) {
                                        TextButton(
                                            onClick = {
                                                returnToPreviousDestination(origin)
                                            },
                                            modifier = Modifier.semantics {
                                                contentDescription =
                                                    "Return from Chat to " + destination
                                            }
                                        ) {
                                            Text("↶ Return to " + destination)
                                        }
                                    }
                                }

                                Row(
                                    modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                                ) {
                                    FilledTonalIconButton(
                                        onClick = { startVoice() },
                                        modifier = Modifier.semantics {
                                            contentDescription = if (listening) "Stop voice dictation"
                                                else "Start voice dictation"
                                        }
                                    ) {
                                        AstraControlGlyph(
                                            if (listening) AstraControl.STOP else AstraControl.VOICE,
                                            tint = if (listening) AstraAurora.mint else AstraAurora.cyan
                                        )
                                    }
                                    OutlinedTextField(
                                        value = input,
                                        onValueChange = {
                                            input = it
                                            if (it.isNotBlank()) commandDeckExpanded = false
                                        },
                                        modifier = Modifier.weight(1f),
                                        placeholder = { Text("Ask Astra anything...") },
                                        maxLines = 4,
                                        shape = RoundedCornerShape(24.dp),
                                        colors = OutlinedTextFieldDefaults.colors(
                                            focusedBorderColor = AstraAurora.cyan,
                                            unfocusedBorderColor = AstraAurora.violet.copy(alpha = 0.40f),
                                            focusedContainerColor = AstraAurora.surface,
                                            unfocusedContainerColor = AstraAurora.surface
                                        ),
                                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                                        keyboardActions = KeyboardActions(onSend = {
                                            if (offlineJob == null) submit(input)
                                        })
                                    )
                                    if (offlineJob != null) {
                                        FilledTonalIconButton(
                                            onClick = {
                                                onDeviceBrain.requestGenerationStop()
                                                offlineJob?.cancel()
                                            },
                                            modifier = Modifier.semantics {
                                                contentDescription = "Stop offline response"
                                            }
                                        ) {
                                            AstraControlGlyph(AstraControl.STOP)
                                        }
                                    } else {
                                        FilledIconButton(
                                            onClick = { submit(input) },
                                            enabled = input.isNotBlank(),
                                            modifier = Modifier.semantics {
                                                contentDescription = "Send message"
                                            }
                                        ) {
                                            AstraControlGlyph(AstraControl.SEND)
                                        }
                                    }
                                }
                            }

                            // ========================================
                            // TASKS
                            // ========================================

                            1 -> {

                                Spacer(
                                    Modifier.height(12.dp)
                                )

                                Text(
                                    "Outstanding: ${tasks.size} | Completed: ${completed.size}"
                                )

                                Spacer(
                                    Modifier.height(12.dp)
                                )

                                LazyColumn {

                                    itemsIndexed(
                                        tasks
                                    ) { index, task ->

                                        Card(
                                            modifier =
                                                Modifier
                                                    .fillMaxWidth()
                                                    .padding(
                                                        vertical = 4.dp
                                                    )
                                        ) {

                                            Column(
                                                modifier = Modifier.fillMaxWidth().padding(12.dp)
                                            ) {
                                                Text(task)
                                                Row(
                                                    modifier = Modifier.fillMaxWidth(),
                                                    horizontalArrangement = Arrangement.End
                                                ) {
                                                    TextButton(
                                                        onClick = {
                                                            discussFrom(
                                                                AstraWorkspaceHandoff.Source.TASK,
                                                                task
                                                            )
                                                        },
                                                        modifier = Modifier.semantics {
                                                            contentDescription = "Discuss task in Chat"
                                                        }
                                                    ) {
                                                        Text("Discuss")
                                                    }
                                                    TextButton(
                                                        onClick = {
                                                            if (index in tasks.indices) {
                                                                completed.add(tasks.removeAt(index))
                                                                persist()
                                                            }
                                                        }
                                                    ) {
                                                        Text("Done")
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    if (completed.isNotEmpty()) {

                                        item {

                                            Spacer(
                                                Modifier.height(16.dp)
                                            )

                                            Text(
                                                "Completed tasks",
                                                style =
                                                    MaterialTheme.typography.titleMedium
                                            )
                                        }

                                        itemsIndexed(
                                            completed
                                        ) { index, task ->

                                            Row(
                                                modifier =
                                                    Modifier.fillMaxWidth(),
                                                verticalAlignment =
                                                    Alignment.CenterVertically
                                            ) {

                                                Text(
                                                    task,
                                                    modifier =
                                                        Modifier.weight(1f)
                                                )

                                                TextButton(
                                                    onClick = {

                                                        if (
                                                            index in completed.indices
                                                        ) {

                                                            tasks.add(
                                                                completed.removeAt(
                                                                    index
                                                                )
                                                            )

                                                            persist()
                                                        }
                                                    }
                                                ) {
                                                    Text("Restore")
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // ========================================
                            // NOTES
                            // ========================================

                            2 -> {

                                Spacer(
                                    Modifier.height(12.dp)
                                )

                                LazyColumn {

                                    itemsIndexed(
                                        notes
                                    ) { index, note ->

                                        Card(
                                            modifier =
                                                Modifier
                                                    .fillMaxWidth()
                                                    .padding(
                                                        vertical = 4.dp
                                                    )
                                        ) {

                                            Column(
                                                modifier =
                                                    Modifier.padding(12.dp)
                                            ) {

                                                Text(note)

                                                Row(
                                                    modifier =
                                                        Modifier.fillMaxWidth(),
                                                    horizontalArrangement =
                                                        Arrangement.End
                                                ) {

                                                    TextButton(
                                                        onClick = {
                                                            discussFrom(
                                                                AstraWorkspaceHandoff.Source.NOTE,
                                                                note
                                                            )
                                                        },
                                                        modifier = Modifier.semantics {
                                                            contentDescription = "Discuss note in Chat"
                                                        }
                                                    ) {
                                                        Text("Discuss")
                                                    }

                                                    TextButton(
                                                        onClick = {

                                                            editingNoteIndex =
                                                                index

                                                            editingNoteText =
                                                                note
                                                        }
                                                    ) {
                                                        Text("Edit")
                                                    }

                                                    TextButton(
                                                        onClick = {

                                                            deleteNoteIndex =
                                                                index
                                                        }
                                                    ) {
                                                        Text("Delete")
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // ========================================
                            // TOOLS
                            // ========================================

                            3 -> {

                                Spacer(
                                    Modifier.height(12.dp)
                                )

                                Text(
                                    "Local tools",
                                    style =
                                        MaterialTheme.typography.titleMedium
                                )

                                Spacer(
                                    Modifier.height(8.dp)
                                )

                                Text(
                                    "Mathematics, finance, combinatorics and text utilities."
                                )

                                Spacer(
                                    Modifier.height(12.dp)
                                )

                                OutlinedTextField(
                                    value = toolInput,
                                    onValueChange = {
                                        toolInput = it
                                        toolOutputShareable = false
                                    },
                                    label = {
                                        Text("Tool command")
                                    },
                                    modifier =
                                        Modifier.fillMaxWidth()
                                )

                                Spacer(
                                    Modifier.height(8.dp)
                                )

                                Button(
                                    onClick = {

                                        val result =
                                            processor.process(
                                                toolInput,
                                                notes,
                                                tasks,
                                                completed
                                            )

                                        toolOutputShareable = !result.sensitive &&
                                            result.action == AssistantAction.NONE &&
                                            result.text.isNotBlank()
                                        toolOutput =
                                            if (result.sensitive) {
                                                copyText(result.text)
                                                "Sensitive result copied to clipboard."
                                            } else {
                                                result.text
                                            }

                                        persist()
                                    }
                                ) {
                                    Text("Run")
                                }

                                Spacer(
                                    Modifier.height(12.dp)
                                )

                                Text(toolOutput)
                                if (toolOutputShareable) {
                                    TextButton(
                                        onClick = {
                                            discussFrom(
                                                AstraWorkspaceHandoff.Source.TOOL_RESULT,
                                                toolOutput
                                            )
                                        }
                                    ) {
                                        Text("Discuss result in Chat")
                                    }
                                }
                            }

                            // ========================================
                            // STUDY HUB
                            // ========================================

                            5 -> {
                                key(studyOpenToken) {
                                    AstraStudyHub(
                                        onBackToChat = { tab = 0 },
                                        onLesson = { topic ->
                                            // Keep any unsent Chat draft intact while a
                                            // Study lesson is opened explicitly.
                                            val priorDraft = input
                                            tab = 0
                                            submit(topic.command)
                                            input = priorDraft
                                        },
                                        selectedSubjectId = studySelectedId,
                                        onSubjectChange = { studySelectedId = it }
                                    )
                                }
                            }

                            // ========================================
                            // SETTINGS
                            // ========================================

                            4 -> {

                                CompositionLocalProvider(
                                    LocalContentColor provides MaterialTheme.colorScheme.onBackground
                                ) {
                                LazyColumn(
                                    contentPadding =
                                        PaddingValues(
                                            vertical = 12.dp
                                        ),
                                    verticalArrangement =
                                        Arrangement.spacedBy(14.dp)
                                ) {

                                    item {
                                        Text(
                                            "Security",
                                            style = MaterialTheme.typography.titleLarge
                                        )
                                        Text(
                                            "Optional Android fingerprint or device PIN unlock. " +
                                                "When enabled, Astra hides private screens after the " +
                                                "selected background delay and blocks screenshots and " +
                                                "app previews throughout. This does not encrypt existing files."
                                        )
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.SpaceBetween
                                        ) {
                                            Text(
                                                "Require fingerprint or PIN",
                                                style = MaterialTheme.typography.bodyMedium,
                                                modifier = Modifier.weight(1f)
                                            )
                                            AstraToggleSquash(
                                                checked = secureLockEnabled,
                                                onCheckedChange = { requested ->
                                                    if (!AstraAppLock.canUnlock(this@MainActivity)) {
                                                        Toast.makeText(
                                                            this@MainActivity,
                                                            "Set up an Android screen lock first.",
                                                            Toast.LENGTH_LONG
                                                        ).show()
                                                    } else {
                                                        requestWorkspaceAuthentication {
                                                            try {
                                                                AstraAppLock.setEnabled(
                                                                    applicationContext, requested
                                                                )
                                                                secureLockEnabled = requested
                                                                workspaceUnlocked = true
                                                                AstraAppLock.protectRecentsAndScreenshots(
                                                                    this@MainActivity, requested
                                                                )
                                                            } catch (failure: Exception) {
                                                                Toast.makeText(
                                                                    this@MainActivity,
                                                                    "Cannot save app lock setting.",
                                                                    Toast.LENGTH_LONG
                                                                ).show()
                                                            }
                                                        }
                                                    }
                                                }
                                            )
                                        }
                                        if (secureLockEnabled) {
                                            var backgroundDelayMenuOpen by remember {
                                                mutableStateOf(false)
                                            }
                                            Spacer(Modifier.height(12.dp))
                                            Text(
                                                "Lock after leaving Astra",
                                                style = MaterialTheme.typography.titleMedium
                                            )
                                            Text(
                                                "Quick app switching can stay unlocked for a chosen " +
                                                    "period. Cold launches always require authentication.",
                                                style = MaterialTheme.typography.bodyMedium
                                            )
                                            Box {
                                                OutlinedButton(
                                                    onClick = { backgroundDelayMenuOpen = true }
                                                ) {
                                                    Text(AstraAppLockPolicy.labelForDelay(
                                                        backgroundLockDelayMillis
                                                    ))
                                                }
                                                DropdownMenu(
                                                    expanded = backgroundDelayMenuOpen,
                                                    onDismissRequest = {
                                                        backgroundDelayMenuOpen = false
                                                    }
                                                ) {
                                                    AstraAppLockPolicy.backgroundDelaysMillis.forEach { delayMs ->
                                                        DropdownMenuItem(
                                                            text = {
                                                                Text(AstraAppLockPolicy.labelForDelay(delayMs))
                                                            },
                                                            onClick = {
                                                                backgroundDelayMenuOpen = false
                                                                if (delayMs != backgroundLockDelayMillis) {
                                                                    requestWorkspaceAuthentication {
                                                                        try {
                                                                            AstraAppLock.setBackgroundDelayMillis(
                                                                                applicationContext, delayMs
                                                                            )
                                                                            backgroundLockDelayMillis = delayMs
                                                                        } catch (_: Exception) {
                                                                            Toast.makeText(
                                                                                this@MainActivity,
                                                                                "Could not save lock delay.",
                                                                                Toast.LENGTH_LONG
                                                                            ).show()
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        )
                                                    }
                                                }
                                            }
                                            Text(
                                                "Screen capture stays blocked at every delay setting. " +
                                                    "Choose Immediately on a shared device.",
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                            Spacer(Modifier.height(16.dp))
                                            Text(
                                                "Lock while Astra is open and idle",
                                                style = MaterialTheme.typography.titleMedium
                                            )
                                            Text(
                                                "Optional inactivity protection. The timer resets " +
                                                    "when you interact with the app.",
                                                style = MaterialTheme.typography.bodyMedium
                                            )
                                            var idleTimeoutMenuOpen by remember {
                                                mutableStateOf(false)
                                            }
                                            Box {
                                                OutlinedButton(
                                                    onClick = { idleTimeoutMenuOpen = true }
                                                ) {
                                                    Text(AstraAppLockPolicy.idleTimeoutLabel(idleTimeoutMillis))
                                                }
                                                DropdownMenu(
                                                    expanded = idleTimeoutMenuOpen,
                                                    onDismissRequest = { idleTimeoutMenuOpen = false }
                                                ) {
                                                    AstraAppLockPolicy.idleTimeoutsMillis.forEach { timeoutMs ->
                                                        DropdownMenuItem(
                                                            text = {
                                                                Text(AstraAppLockPolicy.idleTimeoutLabel(timeoutMs))
                                                            },
                                                            onClick = {
                                                                idleTimeoutMenuOpen = false
                                                                if (timeoutMs != idleTimeoutMillis) {
                                                                    requestWorkspaceAuthentication {
                                                                        try {
                                                                            AstraAppLock.setIdleTimeoutMillis(
                                                                                applicationContext, timeoutMs
                                                                            )
                                                                            idleTimeoutMillis = timeoutMs
                                                                            resetForegroundIdleTimer()
                                                                        } catch (_: Exception) {
                                                                            Toast.makeText(
                                                                                this@MainActivity,
                                                                                "Could not save inactivity lock timeout.",
                                                                                Toast.LENGTH_LONG
                                                                            ).show()
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        )
                                                    }
                                                }
                                            }
                                            Spacer(Modifier.height(8.dp))
                                            OutlinedButton(onClick = {
                                                lockPrivateWorkspace()
                                            }) { Text("Lock Astra now") }
                                        }
                                    }

                                    item {
                                        Text(
                                            "Offline AI models",
                                            style = MaterialTheme.typography.titleMedium
                                        )
                                        Text(
                                            "Astra supports quantized Qwen3 models and runs " +
                                            "its inference directly on this Android phone. " +
                                            "No computer, gateway, subscription, or internet " +
                                            "connection is needed for AI conversation. " +
                                            "Built-in tasks, notes and calculators run locally first."
                                        )
                                        val advancedInstalled =
                                            onDeviceBrain.hasAdvancedModel()
                                        Text(
                                            if (advancedInstalled)
                                                "QWEN3 1.7B FILE DETECTED · TEST ON-DEVICE AI BEFORE TRUSTING INFERENCE"
                                            else "QWEN3 1.7B REQUIRED · DOWNLOAD OR IMPORT MODEL",
                                            style = MaterialTheme.typography.labelMedium,
                                            color = if (advancedInstalled)
                                                MaterialTheme.colorScheme.primary
                                            else MaterialTheme.colorScheme.error
                                        )
                                        Text(
                                            "For LITE updates, import Qwen3 1.7B once from Downloads " +
                                                "or select a FULL Astra APK/ZIP containing the 1.7B model. " +
                                                "The import verifies SHA-256 locally and signed updates " +
                                                "retain the model. Older 0.6B APKs cannot supply it.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Text(
                                            "Astra now requires Qwen3 1.7B Q4_K_M for every " +
                                                "general AI reply; it never switches to Qwen3 0.6B. " +
                                                "FULL builds bundle 1.7B; LITE keeps its 300 MB cap " +
                                                "and imports 1.7B once. If it is missing or cannot " +
                                                "load safely, Astra reports the problem instead " +
                                                "of pretending to answer with a weaker model.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !modelImportRunning &&
                                                offlineJob == null &&
                                                !offlineModelTestRunning,
                                            onClick = { confirmOneTimeModelDownload = true }
                                        ) {
                                            Text("Get free Qwen3 1.7B model")
                                        }
                                        if (modelDownloadJob?.isActive == true) {
                                            TextButton(
                                                onClick = { modelDownloadJob?.cancel() }
                                            ) {
                                                Text("Pause model download")
                                            }
                                        }
                                        OutlinedButton(
                                            enabled = !modelImportRunning &&
                                                offlineJob == null &&
                                                !offlineModelTestRunning,
                                            onClick = {
                                                selectOfflineModelFromFiles()
                                            }
                                        ) {
                                            Text(
                                                if (modelImportRunning) "Importing offline model..."
                                                else "Import offline model once"
                                            )
                                        }
                                        if (modelImportRunning &&
                                            AstraModelImportCoordinator.isRunning()
                                        ) {
                                            OutlinedButton(
                                                onClick = {
                                                    if (AstraModelImportCoordinator.cancel()) {
                                                        modelImportStatus =
                                                            "Cancelling model import and safely clearing its temporary copy..."
                                                    }
                                                }
                                            ) {
                                                Text("Cancel model import")
                                            }
                                        }
                                        if (modelImportStatus.isNotBlank()) {
                                            Text(
                                                modelImportStatus,
                                                style = MaterialTheme.typography.bodyMedium,
                                                color = if (modelImportStatus.contains("FAILED") ||
                                                    modelImportStatus.contains("interrupted", true))
                                                    MaterialTheme.colorScheme.error
                                                else AstraAurora.mint
                                            )
                                        }
                                        Text(
                                            "The full APK includes model weights. With the smaller APK, " +
                                            "you can import a GGUF or previous large APK/ZIP " +
                                            "without downloading the model again. " +
                                            "Keep at least 1.3 GB of additional free phone storage for " +
                                            "copying and verifying the 1.7B model. " +
                                            "Responses may be slow on older phones. " +
                                            "Astra does not transmit these messages to a server.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Text(
                                            "Last offline generation timing · local only",
                                            style = MaterialTheme.typography.titleSmall
                                        )
                                        Text(
                                            onDeviceBrain.lastInferenceTiming(),
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        TextButton(
                                            onClick = {
                                                copyText(onDeviceBrain.lastInferenceTiming())
                                            },
                                            modifier = Modifier.semantics {
                                                contentDescription =
                                                    "Copy content-free offline model timing"
                                            }
                                        ) {
                                            Text("Copy offline timing")
                                        }
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.spacedBy(10.dp)
                                        ) {
                                            OutlinedButton(
                                                enabled = !offlineModelTestRunning &&
                                                    !languageBenchmarkRunning &&
                                                    !modelImportRunning &&
                                                    offlineJob == null &&
                                                    onDeviceBrain.hasLocalModel(),
                                                onClick = {
                                                    offlineModelTestRunning = true
                                                    offlineModelTestStatus = "LOADING AND TESTING LOCAL MODEL..."
                                                    // Commit synchronously before JNI starts: a fatal native
                                                    // signal terminates the process without reaching catch/finally.
                                                    offlineTestPrefs.edit()
                                                        .putBoolean("astra_offline_test_incomplete", true)
                                                        .putString("astra_offline_test_stage", "starting")
                                                        .commit()
                                                    val began = System.nanoTime()
                                                    researchScope.launch {
                                                        var recordedGeneration = false
                                                        try {
                                                            val answer = onDeviceBrain.reply(
                                                                listOf(
                                                                    AstraOnDeviceBrain.Turn(
                                                                        "user",
                                                                        AstraOfflineSelfTest.CHALLENGE
                                                                    )
                                                                ),
                                                                Int.MIN_VALUE,
                                                                diagnosticMaxTokens =
                                                                    AstraGenerationPolicy.DIAGNOSTIC_TOKEN_LIMIT,
                                                                onPartial = { progress ->
                                                                    // Store only generic model stage, never
                                                                    // private model output or chat prompts.
                                                                    if (progress.startsWith("Verifying the local offline model") ||
                                                                        progress.startsWith("Loading the language model")) {
                                                                        offlineTestPrefs.edit()
                                                                            .putString("astra_offline_test_stage",
                                                                                if (progress.startsWith("Loading"))
                                                                                    "native model loading"
                                                                                else "model verification")
                                                                            .commit()
                                                                    } else if (!recordedGeneration &&
                                                                        progress.isNotBlank()) {
                                                                        // Do not persist the generated content.
                                                                        recordedGeneration = true
                                                                        offlineTestPrefs.edit()
                                                                            .putString("astra_offline_test_stage",
                                                                                "token generation")
                                                                            .commit()
                                                                    }
                                                                }
                                                            )
                                                            val elapsed =
                                                                (System.nanoTime() - began) / 1_000_000
                                                            val testResult = AstraOfflineSelfTest.evaluate(
                                                                answer, elapsed
                                                            )
                                                            val actualModel = onDeviceBrain.loadedModelLabel()
                                                                ?: "unknown local model"
                                                            offlineModelTestStatus =
                                                                testResult.message +
                                                                    "\nModel used: " + actualModel +
                                                                    "\nNo prompts were sent to an AI server."
                                                        } catch (error: Exception) {
                                                            offlineModelTestStatus =
                                                                AstraPrivateError.forOwner(
                                                                    AstraPrivateError.Operation.MODEL_SELF_TEST, error
                                                                )
                                                        } finally {
                                                            // A Kotlin exception is recoverable. Only a
                                                            // process-level crash leaves the checkpoint set.
                                                            offlineTestPrefs.edit()
                                                                .putBoolean("astra_offline_test_incomplete", false)
                                                                .remove("astra_offline_test_stage")
                                                                .commit()
                                                            offlineModelTestRunning = false
                                                        }
                                                    }
                                                }
                                            ) {
                                                Text("Test on-device AI")
                                            }
                                            if (offlineModelTestRunning) {
                                                CircularProgressIndicator(
                                                    modifier = Modifier.size(20.dp),
                                                    strokeWidth = 2.dp
                                                )
                                            }
                                        }
                                        Text(
                                            "To verify true offline generation, turn on airplane " +
                                                "mode before tapping Test on-device AI. This test " +
                                                "never contacts the internet or another computer.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        if (offlineModelTestStatus.isNotBlank()) {
                                            Text(
                                                offlineModelTestStatus,
                                                style = MaterialTheme.typography.bodySmall,
                                                color = MaterialTheme.colorScheme.primary
                                            )
                                        }
                                        HorizontalDivider()
                                        Text(
                                            "Conversation quality checks",
                                            style = MaterialTheme.typography.titleSmall
                                        )
                                        Text(
                                            "Runs ten checks through the actual on-device language " +
                                                "model: arithmetic, Russian, Setswana, French, " +
                                                "German and Spanish translations, two-turn " +
                                                "recall, Russian grammar, compound interest " +
                                                "and logical deduction. " +
                                                "Run with airplane mode on to verify offline behavior. " +
                                                "This is a small spot check, not proof of unrestricted " +
                                                "understanding or continual language-model training.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                                        ) {
                                            OutlinedButton(
                                                enabled = !languageBenchmarkRunning &&
                                                    !offlineModelTestRunning &&
                                                    !modelImportRunning &&
                                                    offlineJob == null &&
                                                    onDeviceBrain.hasLocalModel(),
                                                onClick = {
                                                    languageBenchmarkRunning = true
                                                    languageBenchmarkStatus =
                                                        "Running ten local conversation checks..."
                                                    languageBenchmarkJob = researchScope.launch {
                                                        val outcomes = mutableListOf<
                                                            AstraLanguageBenchmark.Outcome
                                                        >()
                                                        try {
                                                            suspend fun sample(
                                                                probe: AstraLanguageBenchmark.Probe,
                                                                prompt: String,
                                                                generation: Int
                                                            ) {
                                                                languageBenchmarkStatus =
                                                                    "Running " + probe.title + "..."
                                                                val started = System.nanoTime()
                                                                val result = onDeviceBrain.reply(
                                                                    listOf(
                                                                        AstraOnDeviceBrain.Turn(
                                                                            "user", prompt
                                                                        )
                                                                    ),
                                                                    generation,
                                                                    diagnosticMaxTokens =
                                                                        AstraGenerationPolicy.DIAGNOSTIC_TOKEN_LIMIT,
                                                                diagnosticIsolated = true
                                                                )
                                                                val elapsed =
                                                                    (System.nanoTime() -
                                                                        started) / 1_000_000
                                                                outcomes.add(
                                                                    AstraLanguageBenchmark.outcome(
                                                                        probe, result, elapsed
                                                                    )
                                                                )
                                                            }

                                                            sample(
                                                                AstraLanguageBenchmark.Probe.ARITHMETIC,
                                                                AstraLanguageBenchmark.MATH_PROMPT,
                                                                Int.MIN_VALUE + 210
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.RUSSIAN,
                                                                AstraLanguageBenchmark.RUSSIAN_PROMPT,
                                                                Int.MIN_VALUE + 211
                                                            )

                                                            languageBenchmarkStatus =
                                                                "Running two-turn context check..."
                                                            val beforeMemory = System.nanoTime()
                                                            val memoryGeneration = Int.MIN_VALUE + 212
                                                            val setup = onDeviceBrain.reply(
                                                                listOf(
                                                                    AstraOnDeviceBrain.Turn(
                                                                        "user",
                                                                        AstraLanguageBenchmark.MEMORY_SETUP
                                                                    )
                                                                ),
                                                                memoryGeneration,
                                                                diagnosticMaxTokens =
                                                                    AstraGenerationPolicy.DIAGNOSTIC_TOKEN_LIMIT,
                                                            diagnosticIsolated = true
                                                            )
                                                            val remembered = onDeviceBrain.reply(
                                                                listOf(
                                                                    AstraOnDeviceBrain.Turn(
                                                                        "user",
                                                                        AstraLanguageBenchmark.MEMORY_SETUP
                                                                    ),
                                                                    AstraOnDeviceBrain.Turn(
                                                                        "assistant", setup
                                                                    ),
                                                                    AstraOnDeviceBrain.Turn(
                                                                        "user",
                                                                        AstraLanguageBenchmark.MEMORY_QUESTION
                                                                    )
                                                                ),
                                                                memoryGeneration,
                                                                diagnosticMaxTokens =
                                                                    AstraGenerationPolicy.DIAGNOSTIC_TOKEN_LIMIT,
                                                            diagnosticIsolated = true
                                                            )
                                                            outcomes.add(
                                                                AstraLanguageBenchmark.outcome(
                                                                    AstraLanguageBenchmark.Probe.CONTEXT,
                                                                    remembered,
                                                                    (System.nanoTime() -
                                                                        beforeMemory) / 1_000_000
                                                                )
                                                            )

                                                            sample(
                                                                AstraLanguageBenchmark.Probe.GRAMMAR,
                                                                AstraLanguageBenchmark.GRAMMAR_PROMPT,
                                                                Int.MIN_VALUE + 213
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.COMPOUND_INTEREST,
                                                                AstraLanguageBenchmark.COMPOUND_INTEREST_PROMPT,
                                                                Int.MIN_VALUE + 214
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.DEDUCTION,
                                                                AstraLanguageBenchmark.DEDUCTION_PROMPT,
                                                                Int.MIN_VALUE + 215
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.SETSWANA,
                                                                AstraLanguageBenchmark.SETSWANA_PROMPT,
                                                                Int.MIN_VALUE + 216
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.FRENCH,
                                                                AstraLanguageBenchmark.FRENCH_PROMPT,
                                                                Int.MIN_VALUE + 217
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.GERMAN,
                                                                AstraLanguageBenchmark.GERMAN_PROMPT,
                                                                Int.MIN_VALUE + 218
                                                            )
                                                            sample(
                                                                AstraLanguageBenchmark.Probe.SPANISH,
                                                                AstraLanguageBenchmark.SPANISH_PROMPT,
                                                                Int.MIN_VALUE + 219
                                                            )
                                                            languageBenchmarkStatus =
                                                                AstraLanguageBenchmark.render(
                                                                    outcomes,
                                                                    onDeviceBrain.loadedModelLabel()
                                                                )
                                                            // Persist only anonymous numeric outcomes.
                                                            // A failed/cancelled run never creates a record.
                                                            runCatching {
                                                                val updated = AstraBenchmarkTrends.append(
                                                                    benchmarkHistory, outcomes,
                                                                    onDeviceBrain.loadedModelLabel(),
                                                                    System.currentTimeMillis()
                                                                )
                                                                storage.setString(
                                                                    "astra_private_benchmark_trends", updated
                                                                )
                                                                benchmarkHistory = updated
                                                            }
                                                        } catch (cancel: CancellationException) {
                                                            languageBenchmarkStatus =
                                                                "Conversation checks cancelled. " +
                                                                    "Partial results are not scored."
                                                            throw cancel
                                                        } catch (error: Exception) {
                                                            languageBenchmarkStatus =
                                                                AstraPrivateError.forOwner(
                                                                    AstraPrivateError.Operation.LANGUAGE_CHECKS, error
                                                                )
                                                        } finally {
                                                            languageBenchmarkRunning = false
                                                            languageBenchmarkJob = null
                                                        }
                                                    }
                                                }
                                            ) {
                                                Text("Run language checks")
                                            }
                                            if (languageBenchmarkRunning &&
                                                !reasoningBenchmarkRunning
                                            ) {
                                                TextButton(
                                                    onClick = {
                                                        languageBenchmarkJob?.cancel()
                                                    }
                                                ) { Text("Stop checks") }
                                            }
                                        }
                                        if (languageBenchmarkStatus.isNotBlank()) {
                                            Text(
                                                languageBenchmarkStatus,
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                            if (!languageBenchmarkRunning) {
                                                TextButton(
                                                    onClick = {
                                                        copyText(languageBenchmarkStatus)
                                                    }
                                                ) { Text("Copy check results") }
                                            }
                                        }
                                        TextButton(
                                            enabled = !languageBenchmarkRunning,
                                            onClick = {
                                                showBenchmarkHistory = !showBenchmarkHistory
                                            }
                                        ) {
                                            Text(if (showBenchmarkHistory) "Hide past phone checks"
                                                else "View past phone checks")
                                        }
                                        if (showBenchmarkHistory) {
                                            Text(
                                                AstraBenchmarkTrends.render(benchmarkHistory),
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                        }
                                        HorizontalDivider()
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Column(modifier = Modifier.weight(1f)) {
                                                Text(
                                                    "Adaptive reasoning · experimental",
                                                    style = MaterialTheme.typography.titleSmall
                                                )
                                                Text(
                                                    "Optional: use Qwen3 thinking mode for " +
                                                        "recognizable multi-step problems. " +
                                                        "Default off until handset tests establish " +
                                                        "a benefit. Can be slower and consume more " +
                                                        "battery; ordinary chat remains fast. " +
                                                        "No cloud processing or weight training.",
                                                    style = MaterialTheme.typography.bodySmall
                                                )
                                            }
                                            AstraToggleSquash(
                                                checked = adaptiveReasoningEnabled,
                                                onCheckedChange = { checked ->
                                                    adaptiveReasoningEnabled = checked
                                                    storage.setBoolean(
                                                        "astra_adaptive_reasoning", checked
                                                    )
                                                },
                                                modifier = Modifier.semantics {
                                                    contentDescription =
                                                        "Adaptive reasoning, experimental"
                                                }
                                            )
                                        }
                                        HorizontalDivider()
                                        Text(
                                            "Reasoning depth checks · Qwen3 1.7B",
                                            style = MaterialTheme.typography.titleSmall
                                        )
                                        Text(
                                            "Eight optional offline checks cover weighted return, " +
                                                "compound growth, bond pricing, NPV, probability, " +
                                                "algebra, deduction and currency risk. These are " +
                                                "narrow final-answer diagnostics, not an AI rating. " +
                                                "They may take time and drain battery; stop at any point. " +
                                                "No personal notes or files enter these questions.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !languageBenchmarkRunning &&
                                                !offlineModelTestRunning &&
                                                !modelImportRunning &&
                                                offlineJob == null &&
                                                onDeviceBrain.hasLocalModel(),
                                            onClick = {
                                                languageBenchmarkRunning = true
                                                reasoningBenchmarkRunning = true
                                                reasoningBenchmarkStatus =
                                                    "Starting eight private offline reasoning checks..."
                                                languageBenchmarkJob = researchScope.launch {
                                                    val results = mutableListOf<
                                                        AstraReasoningBenchmark.Outcome
                                                    >()
                                                    try {
                                                        val probes = AstraReasoningBenchmark.Probe.entries
                                                        for ((index, probe) in probes.withIndex()) {
                                                            reasoningBenchmarkStatus =
                                                                "Reasoning check ${index + 1}/${probes.size}: " +
                                                                    probe.title + "..."
                                                            val started = System.nanoTime()
                                                            val answer = onDeviceBrain.reply(
                                                                listOf(
                                                                    AstraOnDeviceBrain.Turn(
                                                                        "user", probe.prompt
                                                                    )
                                                                ),
                                                                Int.MIN_VALUE + 320 + index,
                                                                diagnosticMaxTokens = 160,
                                                                diagnosticIsolated = true
                                                            )
                                                            results.add(
                                                                AstraReasoningBenchmark.outcome(
                                                                    probe, answer,
                                                                    (System.nanoTime() - started) /
                                                                        1_000_000L
                                                                )
                                                            )
                                                        }
                                                        reasoningBenchmarkStatus =
                                                            AstraReasoningBenchmark.render(
                                                                results, onDeviceBrain.loadedModelLabel()
                                                            )
                                                    } catch (cancel: CancellationException) {
                                                        reasoningBenchmarkStatus =
                                                            "Reasoning checks cancelled. " +
                                                                "Partial results are not scored."
                                                        throw cancel
                                                    } catch (error: Exception) {
                                                        reasoningBenchmarkStatus =
                                                            "Reasoning checks interrupted: " +
                                                                "the offline engine did not finish. " +
                                                                "See Model setup and diagnostics for details."
                                                    } finally {
                                                        reasoningBenchmarkRunning = false
                                                        languageBenchmarkRunning = false
                                                        languageBenchmarkJob = null
                                                    }
                                                }
                                            }
                                        ) {
                                            Text("Run reasoning checks")
                                        }
                                        Text(
                                            "Paired reasoning comparison: four identical offline " +
                                                "questions, each run once in fast mode and once " +
                                                "in thinking mode. Synthetic questions only. " +
                                                "512 tokens per trial; alternating test order. " +
                                                "May require multiple native reloads, consume " +
                                                "battery and take considerable time. " +
                                                "This is NOT a general intelligence rating.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !languageBenchmarkRunning &&
                                                !offlineModelTestRunning &&
                                                !modelImportRunning &&
                                                offlineJob == null &&
                                                onDeviceBrain.hasLocalModel(),
                                            onClick = {
                                                languageBenchmarkRunning = true
                                                reasoningBenchmarkRunning = true
                                                reasoningBenchmarkStatus =
                                                    "Starting paired private reasoning evaluation..."
                                                languageBenchmarkJob = researchScope.launch {
                                                    val comparisons = mutableListOf<
                                                        AstraPairedReasoning.Comparison
                                                    >()
                                                    try {
                                                        val probes = AstraPairedReasoning.probes
                                                        for ((index, probe) in probes.withIndex()) {
                                                            var fast: AstraReasoningBenchmark.Outcome? = null
                                                            var deep: AstraReasoningBenchmark.Outcome? = null
                                                            for ((modeIndex, mode) in
                                                                AstraPairedReasoning.order(index)
                                                                    .withIndex()
                                                            ) {
                                                                reasoningBenchmarkStatus =
                                                                    "Comparison " + (index + 1) +
                                                                        "/" + probes.size + ": " +
                                                                        probe.title + " — " +
                                                                        mode.name.lowercase() + "..."
                                                                val started = System.nanoTime()
                                                                val answer = onDeviceBrain.reply(
                                                                    listOf(
                                                                        AstraOnDeviceBrain.Turn(
                                                                            "user", probe.prompt
                                                                        )
                                                                    ),
                                                                    Int.MIN_VALUE + 600 +
                                                                        index * 2 + modeIndex,
                                                                    diagnosticMaxTokens = 512,
                                                                    diagnosticIsolated = true,
                                                                    diagnosticReasoningOverride =
                                                                        mode == AstraPairedReasoning.Mode.THINK
                                                                )
                                                                val outcome = AstraReasoningBenchmark.outcome(
                                                                    probe, answer,
                                                                    (System.nanoTime() - started) /
                                                                        1_000_000L
                                                                )
                                                                if (mode == AstraPairedReasoning.Mode.FAST) {
                                                                    fast = outcome
                                                                } else {
                                                                    deep = outcome
                                                                }
                                                            }
                                                            comparisons.add(
                                                                AstraPairedReasoning.compare(
                                                                    probe,
                                                                    requireNotNull(fast),
                                                                    requireNotNull(deep)
                                                                )
                                                            )
                                                        }
                                                        reasoningBenchmarkStatus =
                                                            AstraPairedReasoning.render(
                                                                comparisons,
                                                                onDeviceBrain.loadedModelLabel()
                                                            )
                                                    } catch (cancel: CancellationException) {
                                                        reasoningBenchmarkStatus =
                                                            "Paired evaluation cancelled. " +
                                                                "Incomplete trials are not scored."
                                                        throw cancel
                                                    } catch (error: Exception) {
                                                        reasoningBenchmarkStatus =
                                                            "Paired evaluation interrupted. " +
                                                                "No comparison score was recorded. " +
                                                                "Review the local model diagnostics."
                                                    } finally {
                                                        reasoningBenchmarkRunning = false
                                                        languageBenchmarkRunning = false
                                                        languageBenchmarkJob = null
                                                    }
                                                }
                                            }
                                        ) {
                                            Text("Compare fast and thinking modes")
                                        }
                                        Text(
                                            "Multi-turn reasoning: four fixed offline three-question " +
                                                "dialogues test user corrections, topic switches, " +
                                                "financial assumptions and cross-language recall. " +
                                                "Runs on the actual installed 1.7B model. " +
                                                "All conversations are synthetic and isolated; " +
                                                "may take substantial time and battery. " +
                                                "No general intelligence rating is awarded.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !languageBenchmarkRunning &&
                                                !offlineModelTestRunning &&
                                                !modelImportRunning &&
                                                offlineJob == null &&
                                                onDeviceBrain.hasLocalModel(),
                                            onClick = {
                                                languageBenchmarkRunning = true
                                                reasoningBenchmarkRunning = true
                                                reasoningBenchmarkStatus =
                                                    "Starting four synthetic multi-turn Qwen checks..."
                                                languageBenchmarkJob = researchScope.launch {
                                                    val results = mutableListOf<
                                                        AstraMultiTurnReasoningBenchmark.Outcome
                                                    >()
                                                    try {
                                                        val cases = AstraMultiTurnReasoningBenchmark.scenarios
                                                        for ((caseIndex, scenario) in cases.withIndex()) {
                                                            val turns = mutableListOf<AstraOnDeviceBrain.Turn>()
                                                            val generation = Int.MIN_VALUE +
                                                                910 + caseIndex
                                                            val started = System.nanoTime()
                                                            var answer = ""
                                                            var followedEarlyInstructions = 0
                                                            for ((turnIndex, question) in
                                                                scenario.prompts.withIndex()
                                                            ) {
                                                                reasoningBenchmarkStatus =
                                                                    "Multi-turn case " +
                                                                        (caseIndex + 1) + "/" +
                                                                        cases.size + ": " +
                                                                        scenario.title + " — turn " +
                                                                        (turnIndex + 1) + "/3"
                                                                turns.add(AstraOnDeviceBrain.Turn(
                                                                    "user", question
                                                                ))
                                                                answer = onDeviceBrain.reply(
                                                                    turns.toList(),
                                                                    generation,
                                                                    diagnosticMaxTokens = 128,
                                                                    diagnosticIsolated = true
                                                                )
                                                                if (answer.isBlank()) {
                                                                    error("No usable offline answer.")
                                                                }
                                                                if (turnIndex < 2 &&
                                                                    AstraMultiTurnReasoningBenchmark.interimMatches(
                                                                        scenario, turnIndex, answer
                                                                    )
                                                                ) followedEarlyInstructions++
                                                                turns.add(AstraOnDeviceBrain.Turn(
                                                                    "assistant", answer
                                                                ))
                                                            }
                                                            results.add(
                                                                AstraMultiTurnReasoningBenchmark.Outcome(
                                                                    scenario,
                                                                    AstraMultiTurnReasoningBenchmark.score(
                                                                        scenario, answer
                                                                    ),
                                                                    (System.nanoTime() - started) /
                                                                        1_000_000L,
                                                                    followedEarlyInstructions
                                                                )
                                                            )
                                                        }
                                                        reasoningBenchmarkStatus =
                                                            AstraMultiTurnReasoningBenchmark.render(
                                                                results,
                                                                onDeviceBrain.loadedModelLabel()
                                                            )
                                                    } catch (cancel: CancellationException) {
                                                        reasoningBenchmarkStatus =
                                                            "Multi-turn test cancelled. " +
                                                                "Incomplete trials are not scored."
                                                        throw cancel
                                                    } catch (error: Exception) {
                                                        reasoningBenchmarkStatus =
                                                            "Multi-turn test interrupted. " +
                                                                "No score is awarded for incomplete runs. " +
                                                                "Check local model diagnostics."
                                                    } finally {
                                                        reasoningBenchmarkRunning = false
                                                        languageBenchmarkRunning = false
                                                        languageBenchmarkJob = null
                                                    }
                                                }
                                            }
                                        ) {
                                            Text("Test multi-turn Qwen reasoning")
                                        }
                                        if (reasoningBenchmarkRunning) {
                                            TextButton(onClick = {
                                                languageBenchmarkJob?.cancel()
                                            }) { Text("Stop reasoning checks") }
                                        }
                                        if (reasoningBenchmarkStatus.isNotBlank()) {
                                            Text(
                                                reasoningBenchmarkStatus,
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                            if (!reasoningBenchmarkRunning) {
                                                TextButton(onClick = {
                                                    copyText(reasoningBenchmarkStatus)
                                                }) { Text("Copy reasoning results") }
                                            }
                                        }
                                        Text(
                                            "Device diagnostics",
                                            style = MaterialTheme.typography.titleSmall
                                        )
                                        Text(
                                            "Create a local report containing Android version, " +
                                                "device model, available RAM/storage, model files " +
                                                "and the result of the offline self-test. " +
                                                "No conversations, notes, passwords or device IDs " +
                                                "are included. Review the report before sharing.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                                        ) {
                                            OutlinedButton(
                                                onClick = {
                                                    val report = AstraDeviceDiagnostics.render(
                                                        AstraDeviceDiagnostics.capture(
                                                            applicationContext,
                                                            ASTRA_VERSION,
                                                            offlineModelTestStatus,
                                                            onDeviceBrain.loadedModelLabel(),
                                                            languageBenchmarkStatus
                                                        )
                                                    )
                                                    copyText(report)
                                                }
                                            ) {
                                                Text("Copy diagnostics")
                                            }
                                            OutlinedButton(
                                                onClick = {
                                                    val report = AstraDeviceDiagnostics.render(
                                                        AstraDeviceDiagnostics.capture(
                                                            applicationContext,
                                                            ASTRA_VERSION,
                                                            offlineModelTestStatus,
                                                            onDeviceBrain.loadedModelLabel(),
                                                            languageBenchmarkStatus
                                                        )
                                                    )
                                                    shareText(report)
                                                }
                                            ) {
                                                Text("Share report")
                                            }
                                        }
                                        HorizontalDivider()
                                    }

                                    item {
                                        HorizontalDivider()
                                        Text(
                                            "Expand offline language lessons",
                                            style = MaterialTheme.typography.titleMedium
                                        )
                                        Text(
                                            "Astra already includes 191 offline lessons and " +
                                                "768 vocabulary cards across nine languages. " +
                                                "Add up to 10,000 privately imported words for " +
                                                "each language; new four-word lessons are " +
                                                "generated automatically. No AI model download " +
                                                "or internet connection is required.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Box {
                                            OutlinedButton(
                                                enabled = !vocabularyImportRunning,
                                                onClick = {
                                                    vocabularyLanguageMenuOpen = true
                                                }
                                            ) {
                                                Text(
                                                    "Vocabulary: " +
                                                        selectedVocabularyLanguage.replaceFirstChar {
                                                            it.uppercase()
                                                        }
                                                )
                                            }
                                            DropdownMenu(
                                                expanded = vocabularyLanguageMenuOpen,
                                                onDismissRequest = {
                                                    vocabularyLanguageMenuOpen = false
                                                }
                                            ) {
                                                AstraVocabularyStore.supportedLanguages.sorted()
                                                    .forEach { language ->
                                                        DropdownMenuItem(
                                                            text = {
                                                                Text(language.replaceFirstChar {
                                                                    it.uppercase()
                                                                })
                                                            },
                                                            onClick = {
                                                                selectedVocabularyLanguage = language
                                                                importedVocabularyCount =
                                                                    runCatching {
                                                                        vocabularyStore.list(language).size
                                                                    }.getOrDefault(0)
                                                                vocabularyLanguageMenuOpen = false
                                                            }
                                                        )
                                                    }
                                            }
                                        }
                                        Text(
                                            "Imported words in this language: " +
                                                importedVocabularyCount + " / " +
                                                AstraVocabularyStore.MAX_CUSTOM_WORDS_PER_LANGUAGE,
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Text(
                                            "Choose a local UTF-8 .tsv or .txt file. " +
                                                "Each line must contain two columns separated " +
                                                "by a TAB: foreign phrase, then English meaning. " +
                                                "An optional 'phrase TAB translation' header " +
                                                "is accepted. Imported terms stay on this phone. " +
                                                "The ordinary JSON backup saves progress, " +
                                                "but a separate TSV bundle below preserves " +
                                                "your entire imported vocabulary across upgrades.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !vocabularyImportRunning,
                                            onClick = {
                                                importVocabularyLauncher.launch(arrayOf("*/*"))
                                            }
                                        ) {
                                            Text(
                                                if (vocabularyImportRunning)
                                                    "Importing vocabulary..."
                                                else "Import extra vocabulary (TSV)"
                                            )
                                        }
                                        OutlinedButton(
                                            enabled = !vocabularyImportRunning,
                                            onClick = {
                                                exportVocabularyBundleLauncher.launch(
                                                    "Astra-all-language-vocabulary.tsv"
                                                )
                                            }
                                        ) { Text("Export all language vocabulary (TSV)") }
                                        OutlinedButton(
                                            enabled = !vocabularyImportRunning,
                                            onClick = {
                                                restoreVocabularyBundleLauncher.launch(
                                                    arrayOf("text/tab-separated-values", "text/plain", "*/*")
                                                )
                                            }
                                        ) { Text("Restore all language vocabulary (TSV)") }
                                        if (vocabularyImportStatus.isNotBlank()) {
                                            Text(
                                                vocabularyImportStatus,
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                        }
                                        if (importedVocabularyCount > 0) {
                                            TextButton(
                                                enabled = !vocabularyImportRunning,
                                                onClick = { confirmClearVocabulary = true }
                                            ) {
                                                Text("Remove imported words for this language")
                                            }
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                        Text(
                                            "Shared phone files (optional)",
                                            style = MaterialTheme.typography.titleMedium
                                        )
                                        Text(
                                            "Grant once through Android Settings to search " +
                                                "shared filenames under phone storage without " +
                                                "selecting each file. Astra only reads file " +
                                                "names when you type 'search phone report'. " +
                                                "Android grants broad read/write permission, " +
                                                "but Astra's filename search only reads metadata. " +
                                                "No background scanning, copying or uploads. " +
                                                "Other apps' private data is inaccessible. " +
                                                "Revoke the grant in Android Settings.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Text(
                                            if (allFilesGranted) "Access: granted" else "Access: off",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(onClick = {
                                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                                                val intent = Intent(
                                                    Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                                                    Uri.parse("package:" + packageName)
                                                )
                                                try {
                                                    allFilesPermissionLauncher.launch(intent)
                                                } catch (_: Exception) {
                                                    allFilesPermissionLauncher.launch(Intent(
                                                        Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION
                                                    ))
                                                }
                                            }
                                        }) {
                                            Text(if (allFilesGranted) "Review / revoke file access"
                                                else "Grant one-time shared-file access")
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                        Text(
                                            "Your private book library",
                                            style = MaterialTheme.typography.titleMedium
                                        )
                                        Text(
                                            "Import an offline document: " + AstraDocumentText.FORMATS +
                                                ". Astra indexes its extracted text entirely " +
                                                "on this phone and never uploads its contents. " +
                                                "The book is reference context for the offline AI, " +
                                                "not training data for Qwen3's model weights.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Text(
                                            "Books: $importedBookCount. " +
                                                "Ask 'ask book Russian grammar' to retrieve from them.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Text(
                                                "Use imported books in normal AI chat",
                                                style = MaterialTheme.typography.bodyMedium,
                                                modifier = Modifier.weight(1f)
                                            )
                                            Switch(
                                                checked = useBooksInChat,
                                                enabled = importedBookCount > 0,
                                                onCheckedChange = { value ->
                                                    // Stop an active answer before retracting
                                                    // permission to include private books.
                                                    if (!value) {
                                                        onDeviceBrain.requestGenerationStop()
                                                        offlineJob?.cancel()
                                                    }
                                                    useBooksInChat = value
                                                    storage.setBoolean(
                                                        "astra_use_books_in_chat", value
                                                    )
                                                }
                                            )
                                        }
                                        Text(
                                            "Automatic book context is off by default. " +
                                                "Explicit 'ask book ...' works without this switch. " +
                                                "Only short matching passages are provided to the " +
                                                "local model; no remote search or paid service is used.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Text(
                                            "Optional: authorize one Astra Library folder once. " +
                                                "Astra remembers read-only access to that folder, " +
                                                "not your entire phone. Android may prevent " +
                                                "selecting protected folders or storage roots. " +
                                                "Files are scanned only when you tap Import.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !bookImportRunning,
                                            onClick = {
                                                linkLibraryFolderLauncher.launch(null)
                                            }
                                        ) {
                                            Text(if (linkedLibraryFolder)
                                                "Change authorized library folder"
                                            else "Authorize library folder once")
                                        }
                                        if (linkedLibraryFolder) {
                                            OutlinedButton(
                                                enabled = !bookImportRunning,
                                                onClick = {
                                                    bookImportRunning = true
                                                    folderImportStatus =
                                                        "Importing books from authorized folder..."
                                                    researchScope.launch {
                                                        try {
                                                            val result = withContext(
                                                                Dispatchers.IO
                                                            ) {
                                                                AstraFolderAccess.importBooks(
                                                                    applicationContext, localBooks
                                                                )
                                                            }
                                                            importedBookCount =
                                                                localBooks.listBooks().size
                                                            folderImportStatus = result.message()
                                                        } catch (cancel: CancellationException) {
                                                            throw cancel
                                                        } catch (failure: Exception) {
                                                            linkedLibraryFolder =
                                                                AstraFolderAccess.linked(
                                                                    applicationContext
                                                                )
                                                            folderImportStatus =
                                                                AstraPrivateError.forOwner(
                                                                    AstraPrivateError.Operation.FOLDER_IMPORT, failure
                                                                )
                                                        } finally {
                                                            bookImportRunning = false
                                                        }
                                                    }
                                                }
                                            ) { Text("Import books from authorized folder") }
                                            TextButton(onClick = {
                                                try {
                                                    AstraFolderAccess.unlink(
                                                        applicationContext
                                                    )
                                                    linkedLibraryFolder = false
                                                    folderImportStatus =
                                                        "Folder access revoked. " +
                                                        "Already imported private books remain."
                                                } catch (failure: Exception) {
                                                    folderImportStatus =
                                                        AstraPrivateError.forOwner(
                                                            AstraPrivateError.Operation.FOLDER_REVOKE, failure
                                                        )
                                                }
                                            }) { Text("Forget folder authorization") }
                                        }
                                        if (folderImportStatus.isNotBlank()) {
                                            Text(folderImportStatus,
                                                style = MaterialTheme.typography.bodySmall)
                                        }
                                        OutlinedButton(
                                            enabled = !bookImportRunning,
                                            onClick = {
                                                importBookLauncher.launch(arrayOf("*/*"))
                                            }
                                        ) {
                                            Text(if (bookImportRunning) "Importing book..."
                                                else "Import offline document or spreadsheet")
                                        }
                                        if (bookImportStatus.isNotBlank()) {
                                            Text(bookImportStatus,
                                                style = MaterialTheme.typography.bodySmall)
                                        }
                                        if (importedBookCount > 0) {
                                            localBooks.listBooks().take(8).forEach { book ->
                                                Text(
                                                    "• " + book.title + " — " +
                                                        book.chunks + " passages",
                                                    style = MaterialTheme.typography.bodySmall
                                                )
                                            }
                                            OutlinedButton(
                                                enabled = !bookImportRunning,
                                                onClick = { confirmClearBooks = true }
                                            ) { Text("Remove imported books") }
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                        Text(
                                            "Local knowledge & continual neural learning",
                                            style = MaterialTheme.typography.titleMedium
                                        )
                                        Text(
                                            "Astra can train a small on-phone neural topic " +
                                                "adapter from your opted-in conversations. This " +
                                                "updates real neural weights for choosing open-course " +
                                                "context, but does NOT retrain Qwen3 itself. Original " +
                                                "chat messages are not stored in this adapter. " +
                                                "Training is disabled unless you enable it.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Text(
                                                "Learn topics from conversations",
                                                modifier = Modifier.weight(1f),
                                                style = MaterialTheme.typography.bodyMedium
                                            )
                                            Switch(
                                                checked = neuralTrainingEnabled,
                                                onCheckedChange = { enabled ->
                                                    neuralTrainingEnabled = enabled
                                                    storage.setBoolean(
                                                        "astra_neural_learning_opt_in", enabled
                                                    )
                                                }
                                            )
                                        }
                                        Text(
                                            "Local neural updates: $neuralTrainingSteps",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(onClick = {
                                            neuralTrainingEnabled = false
                                            storage.setBoolean(
                                                "astra_neural_learning_opt_in", false
                                            )
                                            neuralLearner.reset()
                                            neuralTrainingSteps = 0
                                        }) { Text("Clear learned neural weights") }
                                        HorizontalDivider()
                                        Text(
                                            "Russian open-course library",
                                            style = MaterialTheme.typography.titleSmall
                                        )
                                        Text(
                                            "Includes compact, source-attributed Russian " +
                                                "reference material. You can refresh extracts " +
                                                "from free Wikibooks and Wiktionary pages. " +
                                                "Only fixed public page names are requested; " +
                                                "your chats, tasks and notes are never uploaded. " +
                                                "Sources remain CC BY-SA 4.0 with attribution.",
                                            style = MaterialTheme.typography.bodySmall
                                        )
                                        OutlinedButton(
                                            enabled = !knowledgeSyncRunning,
                                            onClick = {
                                                knowledgeSyncRunning = true
                                                knowledgeSyncStatus = "Fetching public course pages..."
                                                researchScope.launch {
                                                    try {
                                                        val count = AstraOpenLibrarySync.refresh(
                                                            applicationContext
                                                        ) { completed, total ->
                                                            withContext(Dispatchers.Main) {
                                                                knowledgeSyncStatus =
                                                                    "Public pages: $completed/$total"
                                                            }
                                                        }
                                                        knowledgeSyncStatus =
                                                            "$count licensed pages saved for offline context."
                                                    } catch (cancel: CancellationException) {
                                                        throw cancel
                                                    } catch (error: Exception) {
                                                        knowledgeSyncStatus =
                                                            AstraPrivateError.forOwner(
                                                                AstraPrivateError.Operation.LIBRARY_SYNC, error
                                                            )
                                                    } finally {
                                                        knowledgeSyncRunning = false
                                                    }
                                                }
                                            }
                                        ) {
                                            Text(
                                                if (knowledgeSyncRunning) "Updating open library..."
                                                else "Update free Russian library"
                                            )
                                        }
                                        if (knowledgeSyncStatus.isNotBlank()) {
                                            Text(
                                                knowledgeSyncStatus,
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                        }
                                        HorizontalDivider()
                                    }

                                    item {

                                        Text(
                                            "Astra v$ASTRA_VERSION",
                                            style =
                                                MaterialTheme.typography.titleLarge
                                        )
                                    }

                                    item {

                                        Text(
                                            "A local-first assistant for tasks, notes, daily planning, shopping, habits, language practice, mathematics, finance and unit conversions. Explicit Wikipedia research requires the internet and sends only the requested topic. Open-ended questions are answered by the bundled offline Qwen3 model."
                                        )
                                    }

                                    item {
                                        HorizontalDivider()
                                    }

                                    item {

                                        Text(
                                            "Voice recognition",
                                            style =
                                                MaterialTheme.typography.titleMedium
                                        )
                                    }

                                    item {

                                        Text(
                                            recognitionStatus
                                        )
                                    }

                                    item {
                                        Column(
                                            verticalArrangement =
                                                Arrangement.spacedBy(6.dp)
                                        ) {
                                            Text(
                                                "Preferred AI response language",
                                                style = MaterialTheme.typography.titleSmall
                                            )
                                            Box {
                                                OutlinedButton(
                                                    onClick = {
                                                        aiReplyLanguageMenuOpen = true
                                                    }
                                                ) {
                                                    Text(aiReplyLanguage.display)
                                                }
                                                DropdownMenu(
                                                    expanded = aiReplyLanguageMenuOpen,
                                                    onDismissRequest = {
                                                        aiReplyLanguageMenuOpen = false
                                                    }
                                                ) {
                                                    AstraReplyLanguage.Choice.entries.forEach { choice ->
                                                        DropdownMenuItem(
                                                            text = { Text(choice.display) },
                                                            onClick = {
                                                                aiReplyLanguage = choice
                                                                aiReplyLanguageMenuOpen = false
                                                                storage.setString(
                                                                    "astra_ai_reply_language",
                                                                    choice.id
                                                                )
                                                            }
                                                        )
                                                    }
                                                }
                                            }
                                            Text(
                                                "Applies to open-ended on-device Qwen3 answers; " +
                                                    "fixed skills and translated lesson cards are unchanged. " +
                                                    "Try 'reply in Setswana', 'reply in French', " +
                                                    "or 'reply in auto' in chat. " +
                                                    "The smaller model may not produce fluent answers " +
                                                    "in every language. For a combined language switch, " +
                                                    "say 'speak in French', 'listen in Russian', or " +
                                                    "'use Setswana for voice'. Offline speech also requires " +
                                                    "installed Android language packs.",
                                                style = MaterialTheme.typography.bodySmall
                                            )
                                        }
                                    }

                                    item {
                                        Column(
                                            verticalArrangement =
                                                Arrangement.spacedBy(6.dp)
                                        ) {
                                            Text(
                                                "Recognition language",
                                                style = MaterialTheme.typography.titleSmall
                                            )
                                            Box {
                                                OutlinedButton(
                                                    onClick = {
                                                        speechLanguageMenuOpen = true
                                                    }
                                                ) {
                                                    Text(speechLanguage.displayName)
                                                }

                                                DropdownMenu(
                                                    expanded = speechLanguageMenuOpen,
                                                    onDismissRequest = {
                                                        speechLanguageMenuOpen = false
                                                    }
                                                ) {
                                                    SpeechLanguage.entries.forEach { language ->
                                                        DropdownMenuItem(
                                                            text = {
                                                                Text(language.displayName)
                                                            },
                                                            onClick = {
                                                                speechLanguage = language
                                                                speechLanguageMenuOpen = false
                                                                storage.setString(
                                                                    "speech_language",
                                                                    language.tag
                                                                )
                                                                selectOfflineVoice()
                                                            }
                                                        )
                                                    }
                                                }
                                            }
                                            Text(
                                                "Recognition and text-to-speech need separately installed Android language packs. " +
                                                    "A listed language is not proof of installed offline support. " +
                                                    "System speech fallback may use the internet when allowed.",
                                                style = MaterialTheme.typography.bodySmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant
                                            )
                                        }
                                    }

                                    item {

                                        OutlinedButton(
                                            onClick = {
                                                initializeRecognizer()
                                            }
                                        ) {
                                            Text("Check local recognition")
                                        }
                                    }

                                    item {

                                        Row(
                                            modifier =
                                                Modifier.fillMaxWidth(),
                                            verticalAlignment =
                                                Alignment.CenterVertically
                                        ) {

                                            Text(
                                                "Allow system speech fallback",
                                                modifier =
                                                    Modifier.weight(1f)
                                            )

                                            Switch(
                                                checked =
                                                    allowSystemSpeech,
                                                onCheckedChange = {

                                                    allowSystemSpeech = it

                                                    storage.setBoolean(
                                                        "allow_system_speech",
                                                        it
                                                    )
                                                }
                                            )
                                        }
                                    }

                                    item {

                                        Row(
                                            modifier =
                                                Modifier.fillMaxWidth(),
                                            verticalAlignment =
                                                Alignment.CenterVertically
                                        ) {

                                            Text(
                                                "Automatically send recognized speech",
                                                modifier =
                                                    Modifier.weight(1f)
                                            )

                                            Switch(
                                                checked =
                                                    autoSendVoice,
                                                onCheckedChange = {

                                                    autoSendVoice = it

                                                    storage.setBoolean(
                                                        "auto_send_voice",
                                                        it
                                                    )
                                                }
                                            )
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                    }

                                    item {

                                        Text(
                                            "Speech output",
                                            style =
                                                MaterialTheme.typography.titleMedium
                                        )
                                    }

                                    item {

                                        Row(
                                            modifier =
                                                Modifier.fillMaxWidth(),
                                            verticalAlignment =
                                                Alignment.CenterVertically
                                        ) {

                                            Text(
                                                "Offline voice only",
                                                modifier =
                                                    Modifier.weight(1f)
                                            )

                                            Switch(
                                                checked =
                                                    localOnlyTts,
                                                onCheckedChange = {

                                                    localOnlyTts = it

                                                    storage.setBoolean(
                                                        "local_only_tts",
                                                        it
                                                    )
                                                }
                                            )
                                        }
                                    }

                                    item {

                                        Row(
                                            modifier =
                                                Modifier.fillMaxWidth(),
                                            verticalAlignment =
                                                Alignment.CenterVertically
                                        ) {

                                            Text(
                                                "Speak responses",
                                                modifier =
                                                    Modifier.weight(1f)
                                            )

                                            Switch(
                                                checked =
                                                    speakResponses,
                                                onCheckedChange = {

                                                    speakResponses = it

                                                    storage.setBoolean(
                                                        "speak_responses",
                                                        it
                                                    )
                                                }
                                            )
                                        }
                                    }

                                    item {

                                        Text(
                                            if (offlineVoiceAvailable) {
                                                "Offline voice: $offlineVoiceName"
                                            } else {
                                                "No installed offline voice matching " +
                                                     speechLanguage.displayName + " (" +
                                                     speechLanguage.tag + ")."
                                            }
                                        )
                                    }

                                    item {

                                        OutlinedButton(
                                            onClick = {

                                                selectOfflineVoice()

                                                speak(
                                                    AstraVoiceLanguageCommand.testPhrase(speechLanguage),
                                                    localOnlyTts,
                                                    previewLanguage = speechLanguage
                                                )
                                            }
                                        ) {
                                            Text("Test voice")
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                    }

                                    item {

                                        Text(
                                            "Conversation",
                                            style =
                                                MaterialTheme.typography.titleMedium
                                        )
                                    }

                                    item {

                                        Text(
                                            "Messages: ${history.size} / $MAX_HISTORY"
                                        )
                                    }

                                    item {

                                        OutlinedButton(
                                            onClick = {

                                                copyText(
                                                    exportConversation(
                                                        history
                                                    )
                                                )
                                            }
                                        ) {
                                            Text("Copy chat")
                                        }
                                    }

                                    item {

                                        OutlinedButton(
                                            onClick = {

                                                shareText(
                                                    exportConversation(
                                                        history
                                                    )
                                                )
                                            }
                                        ) {
                                            Text("Share chat")
                                        }
                                    }

                                    item {

                                        OutlinedButton(
                                            onClick = {
                                                showClearDialog = true
                                            }
                                        ) {
                                            Text("Clear chat")
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                    }

                                    item {
                                        HorizontalDivider()
                                    }

                                    item {
                                        Text(
                                            "Data backup & recovery",
                                            style = MaterialTheme.typography.titleLarge
                                        )
                                    }

                                    item {
                                        Text(
                                            "Export a local Astra JSON backup containing chat, notes, " +
                                            "tasks, shopping lists, habits, learning progress and settings. " +
                                            "The file is not encrypted, so store it privately. " +
                                            "Import replaces the current saved data after confirmation. " +
                                            "IMPORTANT: This JSON backup does NOT include imported GGUF " +
                                            "model weights. Before uninstalling Astra for a signing-key " +
                                            "change, keep the original GGUF or FULL APK outside app-private " +
                                            "storage so you can re-import it without downloading again. " +
                                            "Export private vocabulary separately as an all-language " +
                                            "TSV file in the language settings above."
                                        )
                                    }

                                    item {
                                        Column(
                                            verticalArrangement = Arrangement.spacedBy(8.dp)
                                        ) {
                                            OutlinedButton(
                                                onClick = {
                                                    exportBackupLauncher.launch("Astra-backup.json")
                                                }
                                            ) { Text("Export backup") }

                                            OutlinedButton(
                                                onClick = {
                                                    importBackupLauncher.launch(
                                                        arrayOf("application/json", "text/plain", "*/*")
                                                    )
                                                }
                                            ) { Text("Import backup") }
                                        }
                                    }

                                    item {
                                        HorizontalDivider()
                                    }

                                    item {
                                        Text(
                                            "Help & user guide",
                                            style = MaterialTheme.typography.titleLarge
                                        )
                                    }

                                    item {
                                        Text(
                                            "CHAT — Type a request and press Send. Try: hi Astra, help, teach me Russian, calculate 25 * 4, or what can you do? Some requests are not yet supported by the offline command engine."
                                        )
                                    }

                                    item {
                                        Text(
                                            "TASKS — Use the Tasks tab to create and complete tasks. NOTES — Use Notes to save and review information. TOOLS — Open Tools for calculations and utilities."
                                        )
                                    }

                                    item {
                                        Text(
                                            "VOICE — Grant microphone permission, select a supported recognition language in your device settings, then tap Speak. Error 12 means the speech service does not support the selected language; error 13 means its language files are unavailable. An installed text-to-speech voice does not guarantee recognition support."
                                        )
                                    }

                                    item {
                                        Text(
                                            "PRIVACY — Notes, tasks and conversation history are stored on this device. System speech fallback may use network services. Disable fallback for stricter local-only operation."
                                        )
                                    }

                                    item {

                                        Text(
                                            "Privacy and limitations",
                                            style =
                                                MaterialTheme.typography.titleMedium
                                        )
                                    }

                                    item {

                                        Text(
                                            "Conversation history, notes and tasks are stored locally. Clipboard and shared exports may be accessible to other applications."
                                        )
                                    }

                                    item {

                                        Text(
                                            "On-device speech recognition requires a compatible installed speech service. System speech fallback may use network services."
                                        )
                                    }

                                    item {

                                        Text(
                                            "Astra runs a small language model on this device for open-ended questions. Autonomous background agents, scheduled reminders and live market quotes are not included."
                                        )
                                    }
                                }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private fun exportConversation(
        messages: List<ChatMessage>
    ): String {

        return buildString {

            append("ASTRA CONVERSATION\n\n")

            messages.forEach {

                append(it.role)
                append(": ")
                append(it.text)
                append("\n\n")
            }

        }.trim()
    }

    override fun onStart() {
        // onStart is too early to authorize speech: a visible activity can
        // still be paused, behind the device keyguard, or without focus.
        speechForeground = false
        // Enforce a missed background deadline before the private activity is shown.
        // Cold launches are independently locked in onCreate.
        val leftAt = backgroundedAtElapsedMs
        if (secureLockEnabled && leftAt != null && backgroundSessionWasUnlocked) {
            val now = android.os.SystemClock.elapsedRealtime()
            val elapsed = if (now >= leftAt) now - leftAt else -1L
            // Only restore a previously authenticated session within the grace period.
            workspaceUnlocked = AstraAppLockPolicy.unlockedAfterBackground(
                true, backgroundLockDelayMillis, elapsed
            )
        }
        backgroundSessionWasUnlocked = false
        backgroundedAtElapsedMs = null
        super.onStart()
    }

    override fun onResume() {
        super.onResume()
        // A window can be resumed before receiving focus; audio starts only
        // after focus returns and canPlaySpeechNow rechecks hardware state.
        speechForeground = hasWindowFocus()
        resetForegroundIdleTimer()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus) {
            speechForeground = false
            speechSession.cancel()
            recognizer?.cancel()
            listening = false
            tts?.stop()
        } else if (lifecycle.currentState.isAtLeast(
                androidx.lifecycle.Lifecycle.State.RESUMED
            )
        ) {
            speechForeground = true
        }
    }

    override fun onPause() {
        // onStop may be delayed after Home, screen-off or an overlay.
        // Invalidate recognition callbacks before they can send dictated
        // text into a hidden or locked conversation.
        speechForeground = false
        speechSession.cancel()
        recognizer?.cancel()
        listening = false
        tts?.stop()
        idleLockHandler.removeCallbacks(idleLockRunnable)
        super.onPause()
    }

    override fun onStop() {
        // Stop local mic capture and spoken private answers even if app lock
        // is disabled. Cancelling invalidates any queued recognition result.
        speechForeground = false
        speechSession.cancel()
        recognizer?.cancel()
        listening = false
        tts?.stop()
        if (secureLockEnabled) {
            backgroundedAtElapsedMs = android.os.SystemClock.elapsedRealtime()
            backgroundSessionWasUnlocked = workspaceUnlocked
            // Remove private composition even if a return grace period exists.
            // A quick return restores only a previously authenticated session.
            lockPrivateWorkspace()
            // FLAG_SECURE and blocked recents previews remain active throughout.
        }
        super.onStop()
    }

    override fun onDestroy() {
        if (screenOffReceiverRegistered) {
            runCatching { unregisterReceiver(screenOffReceiver) }
            screenOffReceiverRegistered = false
        }
        idleLockHandler.removeCallbacks(idleLockRunnable)
        speechForeground = false
        speechSession.cancel()
        recognizer?.cancel()
        recognizer?.destroy()

        recognizer = null

        tts?.stop()
        tts?.shutdown()

        super.onDestroy()
    }
}
