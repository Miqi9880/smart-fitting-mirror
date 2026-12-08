package com.smartfitting.mirror

import com.smartfitting.mirror.contracts.Garment
import com.smartfitting.mirror.contracts.GarmentCategory
import com.smartfitting.mirror.contracts.GarmentCategory.*
import com.smartfitting.mirror.contracts.GarmentDetails
import com.smartfitting.mirror.contracts.PreviewImage
import com.smartfitting.mirror.tryon.OutfitSelection
import org.junit.Assert.*
import org.junit.Test

class OutfitRecommendationsTest {
    private val shirt = item("shirt", "白色牛津纺衬衫", UPPER_BODY, "白色")
    private val tee = item("tee", "红色宽松 T 恤", UPPER_BODY, "红色")
    private val trousers = item("trousers", "灰色九分西装长裤", LOWER_BODY, "灰色")
    private val skirt = item("skirt", "灰色百褶长裙", SKIRT)
    private val shorts = item("shorts", "米色斜纹短裤", SHORTS, "米色")
    private val dress = item("dress", "藏青短袖 T 恤连衣裙", DRESS)
    private val hat = item("hat", "黑色针织帽", HEADWEAR)
    private val catalog = listOf(shirt, tee, trousers, skirt, shorts, dress, hat)

    @Test fun findsBottomsForTopAndTopsForEachBottomKind() {
        val recommendations = OutfitRecommendations.matching(catalog, shirt, listOf(shirt, skirt))
        assertEquals(listOf(shorts, trousers), recommendations.map { it.garments.single() })
        assertTrue(recommendations.all { "通勤" in it.reason })
        for (bottom in listOf(trousers, skirt, shorts)) {
            val tops = OutfitRecommendations.matching(catalog, bottom, listOf(bottom))
            assertEquals(setOf(shirt, tee), tops.map { it.garments.single() }.toSet())
        }
        assertTrue(OutfitRecommendations.matching(catalog, dress, emptyList()).isEmpty())
        assertTrue(OutfitRecommendations.matching(catalog - shirt, shirt, emptyList()).isEmpty())
    }

    @Test fun sceneOutfitsUseCurrentCatalogAndAvoidCategoryConflicts() {
        val commute = OutfitRecommendations.forScene(catalog, OutfitScene.COMMUTE)
        val casual = OutfitRecommendations.forScene(catalog, OutfitScene.CASUAL)
        assertEquals(listOf(shirt, shorts), commute.first().garments)
        assertTrue(casual.any { it.garments == listOf(dress) })
        for (suggestion in commute + casual) assertTrue(OutfitSelection.compatible(suggestion.garments))
        val updated = OutfitRecommendations.forScene(catalog - shorts, OutfitScene.CASUAL)
        assertTrue(updated.none { shorts in it.garments })
        assertEquals(commute, OutfitRecommendations.forScene(catalog.reversed(), OutfitScene.COMMUTE))
    }

    @Test fun usesExplicitSceneTagsAndHandlesSparseMetadata() {
        val top = item("new", "新单品", UPPER_BODY, tags = listOf("轻运动"))
        assertTrue(OutfitRecommendations.forScene(catalog, OutfitScene.LIGHT_SPORT).isEmpty())
        assertEquals(listOf(top), OutfitRecommendations.forScene(listOf(top), OutfitScene.LIGHT_SPORT).single().garments)
        val reason = OutfitRecommendations.matching(listOf(top, skirt), top, emptyList()).single().reason
        assertEquals("上下装可组合试穿", reason)
    }

    private fun item(id: String, name: String, category: GarmentCategory, color: String? = null,
                     tags: List<String> = emptyList()): Garment {
        val url = "https://example.test/$id.png"
        return Garment(id, name, category, tags, url, PreviewImage(url, 100, 100, null), null,
            GarmentDetails(colors = listOfNotNull(color)))
    }
}
