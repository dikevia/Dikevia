package fr.dikevia.commercial.core.benchmark

/** A/B is a run plan, never the mode of an individual stored answer. */
enum class FptBenchmarkMode {
    CLASSIC, OFF, ON, AB;

    fun campaignModes(): List<FptBenchmarkMode> = if (this == AB) listOf(OFF, ON) else listOf(this)

    fun requestQuestion(question: String): String {
        require(question.isNotBlank() && this != AB)
        return if (this == CLASSIC) question else "SOLON $name: $question"
    }

    fun acceptsStatus(status: String): Boolean = when (this) {
        OFF -> status == "DISABLED"
        ON -> status in setOf(
            "NOT_ATTEMPTED", "NOT_ISOLATED", "NO_BUDGET", "QUESTION_NOT_ALLOWED",
            "WORKER_OFFLINE", "INSUFFICIENT_CANDIDATES", "RANKING_UNAVAILABLE",
            "RANKING_ACCEPTED", "ADAPTER_ERROR", "DISABLED", "NOT_ENTITLED",
        )
        else -> false
    }

    companion object {
        /** Alternate arm order to reduce drift from cache warming and time. */
        fun ordered(modes: List<FptBenchmarkMode>, caseIndex: Int): List<FptBenchmarkMode> {
            require(caseIndex >= 0 && modes.isNotEmpty() && AB !in modes && modes.distinct().size == modes.size)
            if (modes.size == 1) return modes
            require(modes.toSet() == setOf(OFF, ON))
            return if (caseIndex % 2 == 0) listOf(OFF, ON) else listOf(ON, OFF)
        }
    }
}
