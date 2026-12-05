package com.hadtcs.jisr

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.SurfaceTexture
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.hadtcs.jisr.core.Proto
import com.hadtcs.jisr.core.RdClient
import com.hadtcs.jisr.core.int
import com.hadtcs.jisr.core.str
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min

class SessionActivity : Activity(), RdClient.Listener, KeyInputView.Sink {
    private lateinit var prefs: Prefs
    private lateinit var client: RdClient
    private lateinit var decoder: VideoDecoder
    private val ui = Handler(Looper.getMainLooper())

    private lateinit var root: FrameLayout
    private lateinit var texture: TextureView
    private lateinit var cursor: CursorView
    private lateinit var keyInput: KeyInputView
    private lateinit var toolbar: HorizontalScrollView
    private lateinit var keysBar: HorizontalScrollView
    private lateinit var handle: Button
    private lateinit var stats: TextView
    private lateinit var overlay: LinearLayout
    private lateinit var overlayText: TextView
    private lateinit var qualityBtn: Button
    private lateinit var modeBtn: Button
    private var filesDialog: RemoteFilesDialog? = null
    private val downloads = HashMap<Int, DownloadSink>()
    private val pendingNames = HashMap<Int, String>()

    private var target = ""
    private var connected = false
    private var direct = false

    // geometry: remote screen, video aspect, zoom / pan of the content rectangle
    private var remoteW = 1920; private var remoteH = 1080
    private var vidW = 1920; private var vidH = 1080
    private var zoom = 1f
    private var offX = 0f; private var offY = 0f
    private var cw = 1f; private var ch = 1f
    private var curX = 960f; private var curY = 540f       // remote cursor (touchpad mode)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        direct = prefs.directMode
        target = intent.getStringExtra("target") ?: ""
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(build())
        hideSystemBars()

        decoder = VideoDecoder { client.sendJson(mapOf("t" to "keyframe")) }
        decoder.start()
        val saved = prefs.savedKey(target)
        val password = intent.getStringExtra("password")
        client = RdClient(target, password, saved?.first, saved?.second, prefs.server, prefs.deviceName,
            prefs.deviceId, MainActivity.lan, this)
        client.start()
    }

    // ================================================================== layout
    private fun build(): View {
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        texture = TextureView(this)
        texture.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(st: SurfaceTexture, w: Int, h: Int) { decoder.setSurface(Surface(st)); relayout() }
            override fun onSurfaceTextureSizeChanged(st: SurfaceTexture, w: Int, h: Int) { relayout() }
            override fun onSurfaceTextureDestroyed(st: SurfaceTexture): Boolean { decoder.setSurface(null); return true }
            override fun onSurfaceTextureUpdated(st: SurfaceTexture) {}
        }
        root.addView(texture, FrameLayout.LayoutParams(-1, -1))
        cursor = CursorView(this)
        root.addView(cursor, FrameLayout.LayoutParams(-1, -1))
        keyInput = KeyInputView(this, this)
        root.addView(keyInput, FrameLayout.LayoutParams(1, 1))
        root.setOnTouchListener { _, e -> onTouch(e); true }

        // top toolbar
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            val p = Ui.dp(this@SessionActivity, 8f); setPadding(p, p, p, p)
        }
        bar.addView(Ui.chip(this, "✕  " + getString(R.string.disconnect)).apply {
            background = Ui.round(0xE6B91C1C.toInt(), Ui.dp(this@SessionActivity, 8f).toFloat())
            setOnClickListener { finish() }
        })
        bar.addView(Ui.chip(this, "⌨  " + getString(R.string.keyboard)).apply { setOnClickListener { toggleKeyboard() } })
        bar.addView(Ui.chip(this, getString(R.string.keys)).apply {
            setOnClickListener { keysBar.visibility = if (keysBar.visibility == View.VISIBLE) View.GONE else View.VISIBLE }
        })
        modeBtn = Ui.chip(this, "").apply { setOnClickListener { setMode(!direct, true) } }
        bar.addView(modeBtn)
        qualityBtn = Ui.chip(this, "").apply { setOnClickListener { cycleQuality() } }
        bar.addView(qualityBtn)
        bar.addView(Ui.chip(this, "⬆  " + getString(R.string.send_files)).apply { setOnClickListener { pickFiles() } })
        bar.addView(Ui.chip(this, "📁  " + getString(R.string.remote_files)).apply { setOnClickListener { browseFiles() } })
        bar.addView(Ui.chip(this, "⌃").apply { setOnClickListener { showToolbar(false) } })
        toolbar = HorizontalScrollView(this).apply { addView(bar); isHorizontalScrollBarEnabled = false }
        root.addView(toolbar, FrameLayout.LayoutParams(-1, -2, Gravity.TOP))

        handle = Ui.chip(this, "☰").apply {
            visibility = View.GONE
            setOnClickListener { showToolbar(true) }
        }
        root.addView(handle, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply {
            topMargin = Ui.dp(this@SessionActivity, 6f)
        })

        // special keys
        val keys = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            val p = Ui.dp(this@SessionActivity, 6f); setPadding(p, p, p, p)
            setBackgroundColor(0xCC0B1220.toInt())
        }
        for ((label, code) in MODIFIERS) keys.addView(Ui.chip(this, label).apply {
            setOnClickListener { toggleModifier(code, this) }
        })
        for ((label, code) in SPECIAL) keys.addView(Ui.chip(this, label).apply { setOnClickListener { tapKey(code) } })
        keysBar = HorizontalScrollView(this).apply { addView(keys); visibility = View.GONE; isHorizontalScrollBarEnabled = false }
        root.addView(keysBar, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))

        stats = TextView(this).apply {
            setTextColor(0xCCFFFFFF.toInt()); textSize = 11f; setShadowLayer(3f, 0f, 0f, Color.BLACK)
            textDirection = View.TEXT_DIRECTION_LTR
        }
        root.addView(stats, FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM or Gravity.START).apply {
            setMargins(Ui.dp(this@SessionActivity, 8f), 0, 0, Ui.dp(this@SessionActivity, 4f))
        })

        overlay = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            setBackgroundColor(0xF00B1220.toInt())
        }
        overlayText = Ui.text(this, getString(R.string.connecting), 18f, Color.WHITE, true).apply { gravity = Gravity.CENTER }
        overlay.addView(overlayText)
        overlay.addView(Ui.gap(this, 20f))
        overlay.addView(Ui.chip(this, getString(R.string.cancel)).apply { setOnClickListener { finish() } })
        root.addView(overlay, FrameLayout.LayoutParams(-1, -1))
        root.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> relayout() }
        setMode(direct, false)
        updateQualityLabel()
        return root
    }

    private fun hideSystemBars() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.insetsController?.let {
                it.hide(WindowInsets.Type.systemBars())
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
        }
    }

    private val autoHide = Runnable { showToolbar(false) }
    private fun showToolbar(show: Boolean) {
        toolbar.visibility = if (show) View.VISIBLE else View.GONE
        handle.visibility = if (show) View.GONE else View.VISIBLE
        ui.removeCallbacks(autoHide)
        if (show && connected) ui.postDelayed(autoHide, 5000)
    }

    // ================================================================== geometry
    private fun relayout() {
        val vw = root.width.toFloat(); val vh = root.height.toFloat()
        if (vw <= 0 || vh <= 0) return
        val s = min(vw / vidW, vh / vidH)
        cw = vidW * s * zoom; ch = vidH * s * zoom
        offX = if (cw <= vw) (vw - cw) / 2 else offX.coerceIn(vw - cw, 0f)
        offY = if (ch <= vh) (vh - ch) / 2 else offY.coerceIn(vh - ch, 0f)
        val m = Matrix()
        m.setScale(cw / vw, ch / vh)
        m.postTranslate(offX, offY)
        texture.setTransform(m)
        texture.invalidate()
        updateCursor()
    }

    private fun toRemote(x: Float, y: Float): Pair<Int, Int> {
        val rx = ((x - offX) / cw * remoteW).toInt().coerceIn(0, remoteW - 1)
        val ry = ((y - offY) / ch * remoteH).toInt().coerceIn(0, remoteH - 1)
        return rx to ry
    }

    private fun updateCursor() {
        cursor.visible = connected && !direct
        cursor.px = offX + curX / remoteW * cw
        cursor.py = offY + curY / remoteH * ch
        cursor.invalidate()
    }

    private fun zoomAt(factor: Float, fx: Float, fy: Float) {
        val nz = (zoom * factor).coerceIn(1f, 6f)
        val k = nz / zoom
        offX = fx - (fx - offX) * k
        offY = fy - (fy - offY) * k
        zoom = nz
        relayout()
    }

    /** Touchpad mode: keep the pointer on screen while zoomed in. */
    private fun followCursor() {
        if (zoom <= 1.01f) return
        val margin = Ui.dp(this, 40f)
        val px = offX + curX / remoteW * cw; val py = offY + curY / remoteH * ch
        if (px < margin) offX += margin - px
        if (px > root.width - margin) offX -= px - (root.width - margin)
        if (py < margin) offY += margin - py
        if (py > root.height - margin) offY -= py - (root.height - margin)
        relayout()
    }

    // ================================================================== touch
    private var downX = 0f; private var downY = 0f; private var lastX = 0f; private var lastY = 0f
    private var downTime = 0L
    private var moved = false
    private var dragging = false
    private var multi = false
    private var twoMode = 0               // 0 undecided, 1 scroll, 2 zoom/pan
    private var startDist = 0f; private var lastDist = 0f
    private var lastMidX = 0f; private var lastMidY = 0f; private var startMidX = 0f; private var startMidY = 0f
    private var scrollAcc = 0f; private var hScrollAcc = 0f
    private var lastTapTime = 0L; private var lastTapPos = 0 to 0

    private val longPress = Runnable {
        if (moved || multi || !connected) return@Runnable
        root.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
        if (direct) {
            val (rx, ry) = toRemote(downX, downY)
            client.sendInput(Proto.T_MOVE, rx, ry); click(Proto.BTN_RIGHT)
        } else {
            dragging = true
            client.sendInput(Proto.T_BUTTON, Proto.BTN_LEFT, 1)
        }
    }

    private fun click(btn: Int) {
        client.sendInput(Proto.T_BUTTON, btn, 1); client.sendInput(Proto.T_BUTTON, btn, 0)
    }

    private fun onTouch(e: MotionEvent) {
        if (!connected) return
        val slop = Ui.dp(this, 10f)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = e.x; downY = e.y; lastX = e.x; lastY = e.y; downTime = System.currentTimeMillis()
                moved = false; dragging = false; multi = false
                ui.postDelayed(longPress, 450)
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                ui.removeCallbacks(longPress)
                if (e.pointerCount == 2) {
                    multi = true; twoMode = 0
                    startDist = dist(e); lastDist = startDist
                    lastMidX = (e.getX(0) + e.getX(1)) / 2; lastMidY = (e.getY(0) + e.getY(1)) / 2
                    startMidX = lastMidX; startMidY = lastMidY
                    scrollAcc = 0f; hScrollAcc = 0f
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (multi && e.pointerCount >= 2) { twoFingers(e); return }
                if (multi) return
                val dx = e.x - lastX; val dy = e.y - lastY
                if (!moved && hypot(e.x - downX, e.y - downY) > slop) {
                    moved = true
                    if (!dragging) ui.removeCallbacks(longPress)
                    if (direct) {                                 // direct mode: drag = mouse drag
                        val (rx, ry) = toRemote(downX, downY)
                        client.sendInput(Proto.T_MOVE, rx, ry)
                        client.sendInput(Proto.T_BUTTON, Proto.BTN_LEFT, 1)
                        dragging = true
                    }
                }
                if (moved) {
                    if (direct) {
                        val (rx, ry) = toRemote(e.x, e.y); client.sendInput(Proto.T_MOVE, rx, ry)
                    } else {
                        val k = remoteW / cw * 1.6f
                        curX = (curX + dx * k).coerceIn(0f, remoteW - 1f)
                        curY = (curY + dy * k).coerceIn(0f, remoteH - 1f)
                        client.sendInput(Proto.T_MOVE, curX.toInt(), curY.toInt())
                        followCursor(); updateCursor()
                    }
                }
                lastX = e.x; lastY = e.y
            }
            MotionEvent.ACTION_POINTER_UP -> {
                if (multi && e.pointerCount == 2 && twoMode == 0 &&
                    System.currentTimeMillis() - downTime < 350) {
                    if (!direct) click(Proto.BTN_RIGHT)
                    else { val (rx, ry) = toRemote(lastMidX, lastMidY); client.sendInput(Proto.T_MOVE, rx, ry); click(Proto.BTN_RIGHT) }
                    twoMode = 3                                   // consumed as a tap
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                ui.removeCallbacks(longPress)
                if (dragging) { client.sendInput(Proto.T_BUTTON, Proto.BTN_LEFT, 0); dragging = false; return }
                if (multi || moved || e.actionMasked == MotionEvent.ACTION_CANCEL) return
                if (System.currentTimeMillis() - downTime > 450) return
                val now = System.currentTimeMillis()
                if (direct) {
                    var p = toRemote(e.x, e.y)
                    // double-tap: reuse the first position so the computer sees a double-click
                    if (now - lastTapTime < 400 && abs(p.first - lastTapPos.first) + abs(p.second - lastTapPos.second) < remoteW / 50) p = lastTapPos
                    client.sendInput(Proto.T_MOVE, p.first, p.second)
                    lastTapPos = p
                }
                click(Proto.BTN_LEFT)
                lastTapTime = now
                if (toolbar.visibility == View.VISIBLE) showToolbar(false)
            }
        }
    }

    private fun dist(e: MotionEvent) = hypot(e.getX(0) - e.getX(1), e.getY(0) - e.getY(1))

    private fun twoFingers(e: MotionEvent) {
        val d = dist(e)
        val mx = (e.getX(0) + e.getX(1)) / 2; val my = (e.getY(0) + e.getY(1)) / 2
        val decide = Ui.dp(this, 22f)
        if (twoMode == 0) {
            if (abs(d - startDist) > decide) twoMode = 2
            else if (hypot(mx - startMidX, my - startMidY) > decide) twoMode = 1
        }
        if (twoMode == 2) {                                       // pinch: zoom + pan like a map
            if (lastDist > 0) zoomAt(d / lastDist, mx, my)
            offX += mx - lastMidX; offY += my - lastMidY
            relayout()
        } else if (twoMode == 1) {                                // two-finger scroll (natural)
            scrollAcc += (my - lastMidY) * 4f
            hScrollAcc -= (mx - lastMidX) * 4f
            val v = scrollAcc.toInt(); val h = hScrollAcc.toInt()
            if (abs(v) >= 30 || abs(h) >= 30) {
                client.sendInput(Proto.T_WHEEL, v, h); scrollAcc -= v; hScrollAcc -= h
            }
        }
        lastDist = d; lastMidX = mx; lastMidY = my
    }

    private fun setMode(d: Boolean, announce: Boolean) {
        direct = d; prefs.directMode = d
        modeBtn.text = if (d) "👆  " + getString(R.string.mode_direct) else "🖱  " + getString(R.string.mode_touchpad)
        updateCursor()
        if (announce) Toast.makeText(this, if (d) R.string.help_direct else R.string.help_touchpad, Toast.LENGTH_LONG).show()
    }

    private fun cycleQuality() {
        val order = listOf("speed", "balanced", "best")
        prefs.quality = order[(order.indexOf(prefs.quality) + 1) % 3]
        client.sendJson(mapOf("t" to "quality", "q" to prefs.quality))
        updateQualityLabel()
    }

    private fun updateQualityLabel() {
        qualityBtn.text = "⚙  " + getString(when (prefs.quality) { "speed" -> R.string.q_speed; "best" -> R.string.q_best; else -> R.string.q_balanced })
    }

    // ================================================================== keyboard
    private val activeMods = LinkedHashSet<Int>()
    private val modButtons = HashMap<Int, Button>()

    private fun toggleKeyboard() {
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        keyInput.requestFocus()
        imm.showSoftInput(keyInput, InputMethodManager.SHOW_IMPLICIT)
        keysBar.visibility = View.VISIBLE
    }

    private fun toggleModifier(code: Int, b: Button) {
        modButtons[code] = b
        if (!activeMods.remove(code)) activeMods.add(code)
        b.background = Ui.round(if (code in activeMods) Ui.TEAL else 0xCC1E293B.toInt(), Ui.dp(this, 8f).toFloat())
    }

    private fun clearModifiers() {
        activeMods.clear()
        for (b in modButtons.values) b.background = Ui.round(0xCC1E293B.toInt(), Ui.dp(this, 8f).toFloat())
    }

    override fun tapKey(linuxCode: Int) {
        val mods = activeMods.toList()
        for (m in mods) client.sendInput(Proto.T_KEY, m, 1)
        client.sendInput(Proto.T_KEY, linuxCode, 1); client.sendInput(Proto.T_KEY, linuxCode, 0)
        for (m in mods.reversed()) client.sendInput(Proto.T_KEY, m, 0)
        if (mods.isNotEmpty()) ui.post { clearModifiers() }
    }

    override fun typeText(s: String) {
        if (activeMods.isNotEmpty()) {                            // shortcuts like Ctrl+C
            for (c in s) KeyMap.forChar(c.lowercaseChar())?.let { tapKey(it.first) }
            return
        }
        val buf = StringBuilder()
        fun flush() { if (buf.isNotEmpty()) { client.sendJson(mapOf("t" to "text", "s" to buf.toString())); buf.setLength(0) } }
        for (c in s) {
            if (c == '\n') { flush(); tapKey(KeyMap.ENTER) } else buf.append(c)
        }
        flush()
    }

    override fun hardwareKey(event: KeyEvent): Boolean {
        val code = KeyMap.forAndroidKey(event.keyCode) ?: return false
        when (event.action) {
            KeyEvent.ACTION_DOWN -> client.sendInput(Proto.T_KEY, code, 1)
            KeyEvent.ACTION_UP -> client.sendInput(Proto.T_KEY, code, 0)
        }
        return true
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val k = event.keyCode
        if (connected && k != KeyEvent.KEYCODE_BACK && k != KeyEvent.KEYCODE_VOLUME_UP &&
            k != KeyEvent.KEYCODE_VOLUME_DOWN && event.device?.isVirtual == false && hardwareKey(event)) return true
        return super.dispatchKeyEvent(event)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (!connected) { finish(); return }
        AlertDialog.Builder(this).setMessage(R.string.disconnect)
            .setPositiveButton(R.string.disconnect) { _, _ -> finish() }
            .setNegativeButton(R.string.cancel, null).show()
    }

    // ================================================================== files
    private fun pickFiles() {
        val i = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
            .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
        @Suppress("DEPRECATION")
        startActivityForResult(i, REQ_FILES)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_FILES || resultCode != RESULT_OK || data == null) return
        val uris = ArrayList<Uri>()
        data.clipData?.let { c -> for (i in 0 until c.itemCount) uris.add(c.getItemAt(i).uri) } ?: data.data?.let { uris.add(it) }
        for (u in uris) {
            val (name, size) = documentInfo(u)
            val input = contentResolver.openInputStream(u) ?: continue
            client.upload(name, size, input) { pct -> ui.post { stats.text = getString(R.string.uploading, name, pct) } }
        }
    }

    private fun browseFiles() {
        val d = RemoteFilesDialog(this, client) { tid, name -> pendingNames[tid] = name }
        filesDialog = d
        d.show()
    }

    // ================================================================== RdClient.Listener (network thread)
    override fun onStatus(state: String, info: Map<String, Any?>?) {
        ui.post {
            when (state) {
                "connecting" -> overlayText.setText(R.string.connecting)
                "waiting" -> overlayText.setText(R.string.waiting)
                "connected" -> {
                    connected = true
                    remoteW = info?.int("w")?.takeIf { it > 0 } ?: remoteW
                    remoteH = info?.int("h")?.takeIf { it > 0 } ?: remoteH
                    curX = remoteW / 2f; curY = remoteH / 2f
                    overlay.visibility = View.GONE
                    prefs.addRecent(target, info?.str("name") ?: "")
                    client.sendJson(mapOf("t" to "quality", "q" to prefs.quality))
                    showToolbar(true)
                    relayout()
                    Toast.makeText(this, if (direct) R.string.help_direct else R.string.help_touchpad, Toast.LENGTH_LONG).show()
                    if (info?.get("view_only") == true) Toast.makeText(this, R.string.view_only, Toast.LENGTH_LONG).show()
                }
                "failed" -> {
                    val reason = info?.str("reason") ?: "network"
                    if (reason == "password") prefs.forgetKey(target)
                    Toast.makeText(this, failText(reason), Toast.LENGTH_LONG).show()
                    finish()
                }
                "closed" -> if (!isFinishing) {
                    Toast.makeText(this, R.string.session_ended, Toast.LENGTH_SHORT).show(); finish()
                }
            }
        }
    }

    private fun failText(reason: String) = when (reason) {
        "no_server" -> R.string.f_no_server; "server_unreachable" -> R.string.f_server_unreachable
        "offline" -> R.string.f_offline; "password" -> R.string.f_password; "denied" -> R.string.f_denied
        "disabled" -> R.string.f_disabled; "wayland" -> R.string.f_wayland; else -> R.string.f_network
    }

    override fun onVideo(data: ByteArray, off: Int, len: Int, key: Boolean) = decoder.feed(data, off, len, key)

    override fun onMessage(msg: Map<String, Any?>) {
        ui.post {
            when (msg.str("t")) {
                "vsize" -> {
                    vidW = msg.int("w").takeIf { it > 0 } ?: vidW
                    vidH = msg.int("h").takeIf { it > 0 } ?: vidH
                    decoder.setVideoSize(vidW, vidH); relayout()
                }
                "put_done" -> Toast.makeText(this, getString(R.string.sent_ok, msg.str("path")), Toast.LENGTH_LONG).show()
                "get_begin" -> {
                    val tid = msg.int("tid")
                    val sink = DownloadSink(this, msg.str("name").ifEmpty { pendingNames[tid] ?: "file" })
                    sink.size = (msg["size"] as? Number)?.toLong() ?: 0L
                    try { sink.open(); synchronized(downloads) { downloads[tid] = sink } } catch (e: Exception) { sink.abort() }
                }
                "get_end" -> {
                    val sink = synchronized(downloads) { downloads.remove(msg.int("tid")) }
                    sink?.finish()
                    sink?.let { Toast.makeText(this, getString(R.string.downloaded, it.name), Toast.LENGTH_LONG).show() }
                }
                "get_error" -> synchronized(downloads) { downloads.remove(msg.int("tid")) }?.abort()
                else -> filesDialog?.onMessage(msg)
            }
        }
    }

    override fun onDownloadData(tid: Int, data: ByteArray, off: Int, len: Int) {
        val sink = synchronized(downloads) { downloads[tid] } ?: return
        try { sink.write(data, off, len) } catch (_: Exception) { }
    }

    override fun onStats(fps: Int, kbps: Int, rtt: Int, route: String) {
        val r = getString(if (route == "relay") R.string.route_relay else R.string.route_direct)
        ui.post { stats.text = "$fps fps · $rtt ms · ${"%.1f".format(kbps / 1000f)} Mbps · $r" }
    }

    override fun onSavePassword(saltHex: String, keyHex: String) {
        if (intent.getBooleanExtra("remember", true)) prefs.saveKey(target, saltHex, keyHex)
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::client.isInitialized) client.close()
        if (::decoder.isInitialized) decoder.stop()
        synchronized(downloads) { downloads.values.forEach { it.abort() }; downloads.clear() }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) hideSystemBars()
    }

    /** Draws the remote pointer in touchpad mode (the remote screen image has no cursor). */
    class CursorView(ctx: Context) : View(ctx) {
        var px = 0f; var py = 0f; var visible = false
        private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; style = Paint.Style.FILL }
        private val edge = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK; style = Paint.Style.STROKE; strokeWidth = 2.5f }
        private val path = Path()
        private val s = Ui.dp(ctx, 1f).toFloat()

        override fun onDraw(c: Canvas) {
            if (!visible) return
            path.reset()
            path.moveTo(px, py); path.lineTo(px, py + 20 * s); path.lineTo(px + 5 * s, py + 15 * s)
            path.lineTo(px + 9 * s, py + 23 * s); path.lineTo(px + 12 * s, py + 21.5f * s)
            path.lineTo(px + 8 * s, py + 14 * s); path.lineTo(px + 14 * s, py + 14 * s); path.close()
            c.drawPath(path, fill); c.drawPath(path, edge)
        }
    }

    companion object {
        private const val REQ_FILES = 41
        private val MODIFIERS = listOf("Ctrl" to KeyMap.CTRL, "Alt" to KeyMap.ALT, "Shift" to KeyMap.SHIFT, "Win" to KeyMap.META)
        private val SPECIAL = listOf("Esc" to 1, "Tab" to 15, "←" to 105, "↑" to 103, "↓" to 108, "→" to 106,
            "⌫" to 14, "Del" to 111, "Enter" to 28, "Home" to 102, "End" to 107, "PgUp" to 104, "PgDn" to 109,
            "F1" to 59, "F2" to 60, "F3" to 61, "F4" to 62, "F5" to 63, "F6" to 64, "F7" to 65, "F8" to 66,
            "F9" to 67, "F10" to 68, "F11" to 87, "F12" to 88)
    }

}
