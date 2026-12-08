package com.smartfitting.mirror

import com.smartfitting.mirror.contracts.Garment
import com.smartfitting.mirror.contracts.GarmentCategory
import com.smartfitting.mirror.contracts.GarmentCategory.*
import com.smartfitting.mirror.tryon.OutfitSelection

internal enum class OutfitScene(val label: String, private vararg val nameHints: String) {
    COMMUTE("通勤", "衬衫", "polo", "西装", "褶裥", "斜纹", "百褶"),
    CASUAL("日常休闲", "t恤", "polo", "卫衣", "牛仔", "斜纹", "短裙", "连衣裙"),
    LIGHT_SPORT("轻运动", "卫衣", "运动", "束脚");

    fun matches(item: Garment): Boolean {
        val name = item.name.lowercase().filterNot(Char::isWhitespace)
        return item.tags.any { it.trim() == label } || nameHints.any { it in name }
    }
}

internal data class OutfitSuggestion(val garments: List<Garment>, val reason: String)

internal object OutfitRecommendations {
    private const val LIMIT = 3
    private val neutrals = setOf("黑色", "白色", "米白", "本白", "灰色", "浅灰", "深灰", "米色",
        "藏青", "棕色", "black", "white", "gray", "grey", "beige", "navy", "brown", "sand")

    fun isAnchor(category: GarmentCategory): Boolean =
        category == UPPER_BODY || OutfitSelection.isBottom(category)

    fun matching(catalog: List<Garment>, anchor: Garment, worn: Collection<Garment>): List<OutfitSuggestion> {
        if (!isAnchor(anchor.category) || anchor !in catalog) return emptyList()
        val wornIds = worn.mapTo(mutableSetOf()) { it.garmentId }
        return catalog.asSequence()
            .filter { it.garmentId !in wornIds }
            .filter { if (anchor.category == UPPER_BODY) OutfitSelection.isBottom(it.category) else it.category == UPPER_BODY }
            .map { candidate ->
                val scene = OutfitScene.entries.firstOrNull { it.matches(anchor) && it.matches(candidate) }
                val color = colorMatch(anchor, candidate)
                val reasons = listOfNotNull(scene?.let { "适合${it.label}" }, color.reason)
                Ranked(OutfitSuggestion(listOf(candidate), reasons.joinToString(" · ").ifEmpty { "上下装可组合试穿" }),
                    (if (scene == null) 0 else 3) + color.score)
            }
            .sortedWith(order)
            .take(LIMIT)
            .map { it.suggestion }
            .toList()
    }

    fun forScene(catalog: List<Garment>, scene: OutfitScene): List<OutfitSuggestion> {
        val matching = catalog.filter(scene::matches)
        val tops = matching.filter { it.category == UPPER_BODY }
        val bottoms = matching.filter { OutfitSelection.isBottom(it.category) }
        val dress = matching.filter { it.category == DRESS }.minByOrNull { it.garmentId }
        val pairs = tops.flatMap { top ->
            bottoms.map { bottom ->
                val color = colorMatch(top, bottom)
                val reason = listOfNotNull("适合${scene.label}", color.reason).joinToString(" · ")
                Ranked(OutfitSuggestion(listOf(top, bottom), reason), color.score)
            }
        }.sortedWith(order)
        val results = mutableListOf<OutfitSuggestion>()
        val used = mutableSetOf<Garment>()
        val pairLimit = if (dress == null) LIMIT else LIMIT - 1
        for (pair in pairs) {
            val suggestion = pair.suggestion
            if (suggestion.garments.any { it in used }) continue
            results += suggestion
            used += suggestion.garments
            if (results.size == pairLimit) break
        }
        if (dress != null) results += OutfitSuggestion(listOf(dress), "连衣裙可单穿 · 适合${scene.label}")
        if (results.isNotEmpty()) return results
        return (tops + bottoms).sortedBy { it.garmentId }.take(LIMIT)
            .map { OutfitSuggestion(listOf(it), "适合${scene.label}的单品") }
    }

    private data class Ranked(val suggestion: OutfitSuggestion, val score: Int)
    private val order = compareByDescending<Ranked> { it.score }
        .thenBy { it.suggestion.garments.joinToString("/") { garment -> garment.garmentId } }

    private enum class ColorMatch(val score: Int, val reason: String?) {
        NEUTRAL(2, "中性色搭配"),
        SAME(1, "同色搭配"),
        UNKNOWN(0, null),
    }

    private fun colorMatch(first: Garment, second: Garment): ColorMatch {
        val a = first.details.colors.map { it.trim().lowercase() }.filter(String::isNotEmpty)
        val b = second.details.colors.map { it.trim().lowercase() }.filter(String::isNotEmpty)
        return when {
            a.isEmpty() || b.isEmpty() -> ColorMatch.UNKNOWN
            a.any { it in b } -> ColorMatch.SAME
            a.any { it in neutrals } || b.any { it in neutrals } -> ColorMatch.NEUTRAL
            else -> ColorMatch.UNKNOWN
        }
    }
}
