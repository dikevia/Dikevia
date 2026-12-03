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

    var attempts: Int = 1
        private set

    fun reserveRetry(failure: Failure): Boolean {
        if (!failure.retryable || attempts >= 2) return false
        attempts++
        return true
    }
}
