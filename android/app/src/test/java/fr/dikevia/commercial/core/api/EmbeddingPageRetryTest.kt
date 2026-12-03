package fr.dikevia.commercial.core.api

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class EmbeddingPageRetryTest {
    @Test
    fun retriesOneTransientPageFailure() {
        for (failure in listOf(
                EmbeddingPageRetry.Failure.NETWORK,
                EmbeddingPageRetry.Failure.forHttp(503),
                EmbeddingPageRetry.Failure.forHttp(408),
            )) {
            val retry = EmbeddingPageRetry()
            assertTrue(retry.reserveRetry(failure))
            assertEquals(2, retry.attempts)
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
