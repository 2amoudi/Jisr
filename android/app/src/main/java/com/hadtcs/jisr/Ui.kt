package com.hadtcs.jisr

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/** Tiny helpers for building the interface in code (no XML layouts). */
object Ui {
    const val TEAL = 0xFF0F766E.toInt()
    const val TEAL_DARK = 0xFF115E59.toInt()
    const val TEXT = 0xFF0F172A.toInt()
    const val MUTED = 0xFF64748B.toInt()
    const val BORDER = 0xFFE2E8F0.toInt()

    fun dp(ctx: Context, v: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, ctx.resources.displayMetrics).toInt()

    fun round(color: Int, radius: Float, stroke: Int = 0, strokeColor: Int = 0) = GradientDrawable().apply {
        setColor(color); cornerRadius = radius
        if (stroke > 0) setStroke(stroke, strokeColor)
    }

    fun text(ctx: Context, s: CharSequence, size: Float = 15f, color: Int = TEXT, bold: Boolean = false) = TextView(ctx).apply {
        text = s; textSize = size; setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    fun card(ctx: Context): LinearLayout = LinearLayout(ctx).apply {
        orientation = LinearLayout.VERTICAL
        val p = dp(ctx, 14f); setPadding(p, p, p, p)
        background = round(Color.WHITE, dp(ctx, 14f).toFloat(), dp(ctx, 1f), BORDER)
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { bottomMargin = dp(ctx, 12f) }
    }

    fun primary(ctx: Context, s: String) = Button(ctx).apply {
        text = s; setTextColor(Color.WHITE); isAllCaps = false; textSize = 16f
        typeface = Typeface.DEFAULT_BOLD
        background = round(TEAL, dp(ctx, 10f).toFloat())
        val p = dp(ctx, 12f); setPadding(p, p, p, p)
    }

    fun chip(ctx: Context, s: String, dark: Boolean = true) = Button(ctx).apply {
        text = s; isAllCaps = false; textSize = 13f; minWidth = 0; minimumWidth = 0
        minHeight = 0; minimumHeight = 0
        setTextColor(if (dark) Color.WHITE else TEXT)
        background = round(if (dark) 0xCC1E293B.toInt() else Color.WHITE, dp(ctx, 8f).toFloat())
        val h = dp(ctx, 12f); val v = dp(ctx, 8f); setPadding(h, v, h, v)
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { marginEnd = dp(ctx, 6f) }
        gravity = Gravity.CENTER
    }

    fun gap(ctx: Context, h: Float) = View(ctx).apply {
        layoutParams = LinearLayout.LayoutParams(1, dp(ctx, h))
    }

    /** Groups a 9-digit ID as "123 456 789". */
    fun fmtId(id: String) = if (id.length == 9 && id.all { it.isDigit() }) "${id.substring(0, 3)} ${id.substring(3, 6)} ${id.substring(6)}" else id
}
