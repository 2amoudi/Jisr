package com.hadtcs.jisr

import android.content.Context
import android.text.InputType
import android.view.KeyEvent
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection

/** Receives the phone's soft keyboard. Text goes to the computer as text (any language on
 *  Windows), editing keys as real key presses. */
class KeyInputView(ctx: Context, private val sink: Sink) : View(ctx) {
    interface Sink {
        fun typeText(s: String)
        fun tapKey(linuxCode: Int)
        fun hardwareKey(event: KeyEvent): Boolean
    }

    init { isFocusable = true; isFocusableInTouchMode = true }

    override fun onCheckIsTextEditor() = true

    override fun onCreateInputConnection(out: EditorInfo): InputConnection {
        out.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        out.imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN or EditorInfo.IME_ACTION_NONE
        return Conn()
    }

    private inner class Conn : BaseInputConnection(this, false) {
        private var composing = ""

        private fun replace(new: String) {
            var p = 0
            while (p < composing.length && p < new.length && composing[p] == new[p]) p++
            repeat(composing.length - p) { sink.tapKey(KeyMap.BACKSPACE) }
            if (p < new.length) sink.typeText(new.substring(p))
        }

        override fun commitText(text: CharSequence?, newCursorPosition: Int): Boolean {
            replace(text?.toString() ?: ""); composing = ""; return true
        }

        override fun setComposingText(text: CharSequence?, newCursorPosition: Int): Boolean {
            val t = text?.toString() ?: ""
            replace(t); composing = t; return true
        }

        override fun finishComposingText(): Boolean { composing = ""; return true }

        override fun deleteSurroundingText(beforeLength: Int, afterLength: Int): Boolean {
            repeat(beforeLength) { sink.tapKey(KeyMap.BACKSPACE) }
            repeat(afterLength) { sink.tapKey(KeyMap.DELETE) }
            return true
        }

        override fun sendKeyEvent(event: KeyEvent): Boolean = sink.hardwareKey(event)
        override fun getTextBeforeCursor(n: Int, flags: Int): CharSequence = ""
        override fun getTextAfterCursor(n: Int, flags: Int): CharSequence = ""
    }
}

/** Key code tables: characters / Android keys -> Linux input codes (what Jisr sends). */
object KeyMap {
    const val BACKSPACE = 14
    const val DELETE = 111
    const val ENTER = 28
    const val SHIFT = 42
    const val CTRL = 29
    const val ALT = 56
    const val META = 125

    private val chars = HashMap<Char, Int>().apply {
        "1234567890".forEachIndexed { i, c -> put(c, 2 + i) }
        "qwertyuiop".forEachIndexed { i, c -> put(c, 16 + i) }
        "asdfghjkl".forEachIndexed { i, c -> put(c, 30 + i) }
        "zxcvbnm".forEachIndexed { i, c -> put(c, 44 + i) }
        put('-', 12); put('=', 13); put('[', 26); put(']', 27); put('\\', 43); put(';', 39)
        put('\'', 40); put('`', 41); put(',', 51); put('.', 52); put('/', 53); put(' ', 57)
        put('\n', 28); put('\t', 15)
    }
    private val shifted = mapOf('!' to '1', '@' to '2', '#' to '3', '$' to '4', '%' to '5', '^' to '6',
        '&' to '7', '*' to '8', '(' to '9', ')' to '0', '_' to '-', '+' to '=', '{' to '[', '}' to ']',
        '|' to '\\', ':' to ';', '"' to '\'', '<' to ',', '>' to '.', '?' to '/', '~' to '`')

    /** US-layout key for a character: (code, needsShift) or null. */
    fun forChar(c: Char): Pair<Int, Boolean>? {
        chars[c]?.let { return it to false }
        if (c in 'A'..'Z') return chars[c.lowercaseChar()]!! to true
        shifted[c]?.let { return chars[it]!! to true }
        return null
    }

    private val android = HashMap<Int, Int>().apply {
        val letters = "abcdefghijklmnopqrstuvwxyz"
        for ((i, c) in letters.withIndex()) put(KeyEvent.KEYCODE_A + i, chars[c]!!)
        for (i in 0..9) put(KeyEvent.KEYCODE_0 + i, chars['0' + i]!!)
        put(KeyEvent.KEYCODE_ENTER, 28); put(KeyEvent.KEYCODE_NUMPAD_ENTER, 96); put(KeyEvent.KEYCODE_DEL, 14)
        put(KeyEvent.KEYCODE_FORWARD_DEL, 111); put(KeyEvent.KEYCODE_TAB, 15); put(KeyEvent.KEYCODE_SPACE, 57)
        put(KeyEvent.KEYCODE_ESCAPE, 1); put(KeyEvent.KEYCODE_DPAD_UP, 103); put(KeyEvent.KEYCODE_DPAD_DOWN, 108)
        put(KeyEvent.KEYCODE_DPAD_LEFT, 105); put(KeyEvent.KEYCODE_DPAD_RIGHT, 106)
        put(KeyEvent.KEYCODE_SHIFT_LEFT, 42); put(KeyEvent.KEYCODE_SHIFT_RIGHT, 54)
        put(KeyEvent.KEYCODE_CTRL_LEFT, 29); put(KeyEvent.KEYCODE_CTRL_RIGHT, 97)
        put(KeyEvent.KEYCODE_ALT_LEFT, 56); put(KeyEvent.KEYCODE_ALT_RIGHT, 100)
        put(KeyEvent.KEYCODE_META_LEFT, 125); put(KeyEvent.KEYCODE_META_RIGHT, 126)
        put(KeyEvent.KEYCODE_MOVE_HOME, 102); put(KeyEvent.KEYCODE_MOVE_END, 107)
        put(KeyEvent.KEYCODE_PAGE_UP, 104); put(KeyEvent.KEYCODE_PAGE_DOWN, 109); put(KeyEvent.KEYCODE_INSERT, 110)
        put(KeyEvent.KEYCODE_COMMA, 51); put(KeyEvent.KEYCODE_PERIOD, 52); put(KeyEvent.KEYCODE_MINUS, 12)
        put(KeyEvent.KEYCODE_EQUALS, 13); put(KeyEvent.KEYCODE_LEFT_BRACKET, 26); put(KeyEvent.KEYCODE_RIGHT_BRACKET, 27)
        put(KeyEvent.KEYCODE_BACKSLASH, 43); put(KeyEvent.KEYCODE_SEMICOLON, 39); put(KeyEvent.KEYCODE_APOSTROPHE, 40)
        put(KeyEvent.KEYCODE_SLASH, 53); put(KeyEvent.KEYCODE_GRAVE, 41); put(KeyEvent.KEYCODE_CAPS_LOCK, 58)
        for (i in 0 until 10) put(KeyEvent.KEYCODE_F1 + i, 59 + i)
        put(KeyEvent.KEYCODE_F11, 87); put(KeyEvent.KEYCODE_F12, 88)
    }

    fun forAndroidKey(code: Int): Int? = android[code]
}
