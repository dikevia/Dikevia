package fr.dikevia.commercial.core.api

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class EmbeddingPageRetryTest {
    @Test
    fun retriesTransientPageFailuresWithBoundedBackoff() {
        for (failure in listOf(
                EmbeddingPageRetry.Failure.NETWORK,
                EmbeddingPageRetry.Failure.forHttp(503),
                EmbeddingPageRetry.Failure.forHttp(408),
            )) {
            val retry = EmbeddingPageRetry()
            for ((index, delay) in listOf(1_000L, 5_000L, 15_000L, 30_000L).withIndex()) {
                assertTrue(retry.reserveRetry(failure))
                assertEquals(index + 2, retry.attempts)
                assertEquals(delay, retry.delayMs)
            }
            assertFalse(retry.reserveRetry(failure))
        }
    }

    @Test
    fun neverRetriesKnownPermanentFailures() {
        val retry = EmbeddingPageRetry()
        assertFalse(retry.reserveRetry(EmbeddingPageRetry.Failure.forHttp(404)))
        assertFalse(retry.reserveRetry(EmbeddingPageRetry.Failure.MODEL))
        assertEquals(1, retry.attempts)
    }
}
