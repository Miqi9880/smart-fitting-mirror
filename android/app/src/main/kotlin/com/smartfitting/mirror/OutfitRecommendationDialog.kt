package com.smartfitting.mirror

import android.app.AlertDialog
import android.content.Context
import com.smartfitting.mirror.contracts.Garment
import com.smartfitting.mirror.contracts.GarmentCategory.UPPER_BODY

internal class OutfitRecommendationDialog(private val context: Context) {
    private var dialog: AlertDialog? = null

    fun show(catalog: List<Garment>, worn: List<Garment>, apply: (OutfitSuggestion) -> Unit) {
        val anchors = worn.filter { OutfitRecommendations.isAnchor(it.category) && it in catalog }
        val scenes = OutfitScene.entries
        val choices = anchors.map { "为${it.name}推荐${complement(it)}" } + scenes.map { it.label }
        open("穿搭推荐") {
            setItems(choices.toTypedArray()) { _, index ->
                val anchor = anchors.getOrNull(index)
                if (anchor != null) {
                    showResults("为${anchor.name}推荐${complement(anchor)}",
                        OutfitRecommendations.matching(catalog, anchor, worn), apply)
                } else {
                    val scene = scenes[index - anchors.size]
                    showResults("${scene.label}推荐", OutfitRecommendations.forScene(catalog, scene), apply)
                }
            }
        }
    }

    fun dismiss() {
        dialog?.dismiss()
        dialog = null
    }

    private fun complement(item: Garment) = if (item.category == UPPER_BODY) "下装" else "上衣"

    private fun showResults(title: String, suggestions: List<OutfitSuggestion>, apply: (OutfitSuggestion) -> Unit) {
        open(title) {
            if (suggestions.isEmpty()) {
                setMessage("当前衣柜暂无合适的推荐。")
            } else {
                val labels = suggestions.map { suggestion ->
                    "试穿 ${suggestion.garments.joinToString(" ＋ ") { it.name }}\n${suggestion.reason}"
                }
                setItems(labels.toTypedArray()) { _, index -> apply(suggestions[index]) }
            }
        }
    }

    private fun open(title: String, setup: AlertDialog.Builder.() -> Unit) {
        dismiss()
        val next = AlertDialog.Builder(context).setTitle(title).setNegativeButton("关闭", null).apply(setup).create()
        dialog = next
        next.setOnDismissListener { if (dialog === next) dialog = null }
        next.show()
    }
}
