package fr.dikevia.commercial.feature.home

import fr.dikevia.commercial.core.api.DikeviaChatSource
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class JurisAnswerReferencesTest {
    @Test
    fun citationIsLinkedInPlaceWithoutDuplicatingTheSourceList() {
        val url = "https://www.legifrance.gouv.fr/"
        val parts = jurisAnswerParts("Voici la règle. [source:official]\n\nVoici son application.",
            listOf(DikeviaChatSource("official", "CGFP, article L823-1", url)))
        assertEquals(url, parts.single { it.url != null }.url)
        assertEquals("Voici la règle. (CGFP, article L823-1)\n\nVoici son application.",
            parts.joinToString("") { it.text })
    }

    @Test
    fun ambiguousCitationCannotLinkToEitherSource() {
        val parts = jurisAnswerParts("Voir [source:same].", listOf(
            DikeviaChatSource("same", "Source A", "https://example.test/a"),
            DikeviaChatSource("same", "Source B", "https://example.test/b")
        ))
        assertEquals("Voir (référence indisponible).", parts.joinToString("") { it.text })
        assertFalse(parts.any { it.url != null })
    }

    @Test
    fun referencePanelSeparatesExactCitationsFromOtherSources() {
        val entries = jurisReferenceEntries("Règle [source:official] et [source:official]. [source:same]",
            listOf(
                DikeviaChatSource("official", "Article", "https://example.test/article"),
                DikeviaChatSource("other", "Autre texte", null),
                DikeviaChatSource("same", "Ambigu A", "https://example.test/a"),
                DikeviaChatSource("same", "Ambigu B", "https://example.test/b"),
                DikeviaChatSource("", "Sans identifiant", null)
            ))
        assertEquals(listOf("official", "other", ""), entries.map { it.source.id })
        assertEquals(listOf(true, false, false), entries.map { it.citedInAnswer })
        assertNull(entries[1].source.url)
    }

    @Test
    fun documentaryAnswerKeepsItsSourceWithoutMakingPrivateSourcesClickable() {
        val parts = jurisAnswerParts("Mode documentaire.", listOf(DikeviaChatSource("private", "Pièce locale", null)))
        assertEquals("Mode documentaire.\n\nSources à consulter\nPièce locale", parts.joinToString("") { it.text })
        assertNull(parts.last().url)
    }
}
