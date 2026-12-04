package fr.dikevia.commercial.core.api

/** Only retry an interrupted or temporarily unavailable bridge navigation. */
internal class EmbeddingPageRetry {
    enum class Failure(val retryable: Boolean) {
        NETWORK(true), TEMPORARY_HTTP(true), PERMANENT_HTTP(false), MODEL(false);

        companion object {
            fun forHttp(status: Int?): Failure =
                if (status != null && (status == 408 || status in 500..599)) TEMPORARY_HTTP else PERMANENT_HTTP
        }
    }

    // Render's free service can still be waking after the first short retry.
    // Retry only transient bridge failures, with bounded backoff.
    private val retryDelaysMs = longArrayOf(1_000L, 5_000L, 15_000L, 30_000L)

    var attempts: Int = 1
        private set

    val delayMs: Long
        get() = retryDelaysMs.getOrElse(attempts - 2) { 0L }

    fun reserveRetry(failure: Failure): Boolean {
        if (!failure.retryable || attempts > retryDelaysMs.size) return false
        attempts++
        return true
    }
}
