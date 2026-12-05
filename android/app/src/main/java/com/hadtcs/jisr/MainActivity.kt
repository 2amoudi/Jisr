package com.hadtcs.jisr

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import com.hadtcs.jisr.core.LanDiscovery

class MainActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var target: EditText
    private lateinit var lanBox: LinearLayout
    private lateinit var recentBox: LinearLayout
    private val handler = Handler(Looper.getMainLooper())
    private var multicastLock: WifiManager.MulticastLock? = null

    private val refresher = object : Runnable {
        override fun run() { refreshLists(); handler.postDelayed(this, 2000) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        setContentView(build())
    }

    override fun onResume() {
        super.onResume()
        try {
            val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            multicastLock = wifi.createMulticastLock("jisr").apply { setReferenceCounted(false); acquire() }
        } catch (_: Exception) { }
        lan.start()
        handler.post(refresher)
    }

    override fun onPause() {
        super.onPause()
        handler.removeCallbacks(refresher)
        lan.stop()
        try { multicastLock?.release() } catch (_: Exception) { }
    }

    private fun build(): View {
        val dp = { v: Float -> Ui.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18f), dp(18f), dp(18f), dp(18f))
        }
        val scroll = ScrollView(this).apply { addView(root); isFillViewport = true }
        // Android 15 draws behind the system bars: keep content clear of them
        scroll.setOnApplyWindowInsetsListener { v, insets ->
            @Suppress("DEPRECATION")
            v.setPadding(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
            insets
        }

        // header
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        head.addView(ImageView(this).apply { setImageResource(R.mipmap.ic_launcher) }, LinearLayout.LayoutParams(dp(52f), dp(52f)))
        val titles = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12f), 0, dp(12f), 0) }
        titles.addView(Ui.text(this, getString(R.string.app_name), 26f, Ui.TEAL, true))
        titles.addView(Ui.text(this, getString(R.string.tagline), 14f, Ui.MUTED))
        head.addView(titles)
        root.addView(head)
        root.addView(Ui.gap(this, 16f))

        // connect card
        val card = Ui.card(this)
        card.addView(Ui.text(this, getString(R.string.control_title), 16f, Ui.TEXT, true))
        card.addView(Ui.gap(this, 8f))
        target = EditText(this).apply {
            hint = getString(R.string.target_hint)
            textSize = 22f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            imeOptions = EditorInfo.IME_ACTION_GO
            textDirection = View.TEXT_DIRECTION_LTR
            gravity = Gravity.CENTER
            setSingleLine()
            setOnEditorActionListener { _, _, _ -> startConnect(text.toString()); true }
        }
        card.addView(target)
        card.addView(Ui.gap(this, 8f))
        card.addView(Ui.primary(this, getString(R.string.connect)).apply { setOnClickListener { startConnect(target.text.toString()) } },
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        root.addView(card)

        // lists
        val lists = Ui.card(this)
        lists.addView(Ui.text(this, getString(R.string.lan_devices), 14f, Ui.MUTED, true))
        lanBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        lists.addView(lanBox)
        lists.addView(Ui.gap(this, 10f))
        lists.addView(Ui.text(this, getString(R.string.recent), 14f, Ui.MUTED, true))
        recentBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        lists.addView(recentBox)
        root.addView(lists)

        // server
        val srv = Ui.card(this)
        srv.addView(Ui.text(this, getString(R.string.server), 14f, Ui.MUTED, true))
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val server = EditText(this).apply {
            setText(prefs.server); textDirection = View.TEXT_DIRECTION_LTR; setSingleLine()
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        }
        row.addView(server, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(Ui.chip(this, getString(R.string.save), dark = false).apply {
            background = Ui.round(Ui.TEAL, Ui.dp(this@MainActivity, 8f).toFloat()); setTextColor(Color.WHITE)
            setOnClickListener {
                prefs.server = server.text.toString()
                Toast.makeText(this@MainActivity, R.string.saved, Toast.LENGTH_SHORT).show()
            }
        })
        srv.addView(row)
        root.addView(srv)

        // about
        val about = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(0, dp(8f), 0, 0) }
        about.addView(Ui.text(this, getString(R.string.developer), 13f, Ui.MUTED).apply { gravity = Gravity.CENTER })
        about.addView(TextView(this).apply {
            text = "hadtcs.com  ·  0575566369"; textSize = 13f; setTextColor(Ui.TEAL); gravity = Gravity.CENTER
            textDirection = View.TEXT_DIRECTION_LTR
            setOnClickListener { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://hadtcs.com"))) }
        })
        about.addView(Ui.text(this, "${getString(R.string.free_note)} · ${getString(R.string.version)} ${BuildConfig.VERSION_NAME}", 12f, Ui.MUTED)
            .apply { gravity = Gravity.CENTER })
        root.addView(about)
        return scroll
    }

    private fun row(label: String, sub: String, onClick: () -> Unit) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        val p = Ui.dp(this@MainActivity, 10f); setPadding(p, p, p, p)
        background = Ui.round(0xFFF1F5F9.toInt(), Ui.dp(this@MainActivity, 10f).toFloat())
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { topMargin = Ui.dp(this@MainActivity, 6f) }
        addView(Ui.text(this@MainActivity, label, 15f, Ui.TEXT, true))
        addView(Ui.text(this@MainActivity, sub, 13f, Ui.MUTED).apply { textDirection = View.TEXT_DIRECTION_LTR })
        setOnClickListener { onClick() }
    }

    private fun refreshLists() {
        lanBox.removeAllViews()
        val hosts = lan.current()
        if (hosts.isEmpty()) lanBox.addView(Ui.text(this, "—", 13f, Ui.MUTED))
        for (h in hosts) lanBox.addView(row(h.name, "${Ui.fmtId(h.id)}  ·  ${h.ip}  ·  ${h.os}") { startConnect(h.id, h.name) })
        recentBox.removeAllViews()
        val rec = prefs.recent()
        if (rec.isEmpty()) recentBox.addView(Ui.text(this, getString(R.string.none_yet), 13f, Ui.MUTED))
        for (r in rec) recentBox.addView(row(r.name.ifEmpty { Ui.fmtId(r.id) }, Ui.fmtId(r.id)) { startConnect(r.id, r.name) })
    }

    private fun startConnect(raw: String, name: String = "") {
        val id = raw.replace(" ", "").trim()
        if (id.isEmpty()) return
        if (prefs.savedKey(id) != null) { open(id, null, true, name); return }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val p = Ui.dp(this@MainActivity, 20f); setPadding(p, Ui.dp(this@MainActivity, 8f), p, 0)
        }
        val pw = EditText(this).apply {
            hint = getString(R.string.password)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val remember = CheckBox(this).apply { text = getString(R.string.remember); isChecked = true }
        box.addView(pw); box.addView(remember)
        AlertDialog.Builder(this)
            .setTitle(getString(R.string.password_title))
            .setMessage(R.string.password_msg)
            .setView(box)
            .setPositiveButton(R.string.connect) { _, _ -> open(id, pw.text.toString().ifEmpty { null }, remember.isChecked, name) }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun open(id: String, password: String?, remember: Boolean, name: String) {
        startActivity(Intent(this, SessionActivity::class.java)
            .putExtra("target", id).putExtra("password", password)
            .putExtra("remember", remember).putExtra("name", name))
    }

    companion object {
        val lan = LanDiscovery()
    }
}
