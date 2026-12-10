package fr.dikevia.commercial.feature.home

import fr.dikevia.commercial.core.api.DikeviaChatSource

internal data class JurisAnswerPart(val text: String, val url: String? = null)

private val sourceMarker = Regex("""\[source:([A-Za-z0-9._:-]{1,200})]""")

internal fun jurisAnswerParts(content: String, sources: List<DikeviaChatSource>): List<JurisAnswerPart> {
    val byId = sources.groupBy { it.id }
    val citedIds = mutableSetOf<String>()
    return buildList {
        var offset = 0
        for (marker in sourceMarker.findAll(content)) {
            add(JurisAnswerPart(content.substring(offset, marker.range.first)))
            val id = marker.groupValues[1]
            val source = byId[id]?.singleOrNull()
            if (source != null) {
                add(JurisAnswerPart("(${source.label})", source.url))
                citedIds.add(id)
            } else {
                add(JurisAnswerPart("(référence indisponible)"))
            }
            offset = marker.range.last + 1
        }
        add(JurisAnswerPart(content.substring(offset)))
        val uncited = sources.filter { it.id !in citedIds && (it.id.isEmpty() || byId[it.id]?.size == 1) }
        if (uncited.isNotEmpty()) {
            add(JurisAnswerPart("\n\nSources à consulter"))
            uncited.forEach { add(JurisAnswerPart("\n${it.label}", it.url)) }
        }
    }
}
