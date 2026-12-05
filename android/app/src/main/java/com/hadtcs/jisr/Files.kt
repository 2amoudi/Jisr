package com.hadtcs.jisr

import android.app.Activity
import android.app.AlertDialog
import android.content.ContentValues
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.view.Gravity
import android.view.View
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView
import com.hadtcs.jisr.core.RdClient
import com.hadtcs.jisr.core.long
import com.hadtcs.jisr.core.str
import java.io.File
import java.io.FileOutputStream
import java.io.OutputStream

/** Saves downloaded files into Downloads/Jisr. */
class DownloadSink(private val act: Activity, val name: String) {
    private var out: OutputStream? = null
    private var uri: Uri? = null
    private var file: File? = null
    var done = 0L
    var size = 0L

    fun open() {
        if (Build.VERSION.SDK_INT >= 29) {
            val v = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Jisr")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            uri = act.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v)
            out = uri?.let { act.contentResolver.openOutputStream(it) }
        } else {
            val dir = File(act.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), "Jisr").apply { mkdirs() }
            file = File(dir, name)
            out = FileOutputStream(file)
        }
    }

    fun write(b: ByteArray, off: Int, len: Int) { out?.write(b, off, len); done += len }

    fun finish() {
        try { out?.close() } catch (_: Exception) { }
        uri?.let { act.contentResolver.update(it, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null) }
    }

    fun abort() {
        try { out?.close() } catch (_: Exception) { }
        uri?.let { act.contentResolver.delete(it, null, null) }
        file?.delete()
    }
}

/** Picks name + size of a document chosen with the system file picker. */
fun Activity.documentInfo(uri: Uri): Pair<String, Long> {
    var name = "file"; var size = 0L
    contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
        if (c.moveToFirst()) {
            c.getString(0)?.let { name = it }
            if (!c.isNull(1)) size = c.getLong(1)
        }
    }
    return name to size
}

/** Browses the remote computer's folders; tap a file to download it. */
class RemoteFilesDialog(private val act: Activity, private val client: RdClient, private val onDownload: (Int, String) -> Unit) {
    private val pathView = TextView(act).apply { textSize = 13f; textDirection = View.TEXT_DIRECTION_LTR; setPadding(0, 0, 0, Ui.dp(act, 6f)) }
    private val entries = ArrayList<Map<String, Any?>>()
    private val labels = ArrayList<String>()
    private val adapter = ArrayAdapter(act, android.R.layout.simple_list_item_1, labels)
    private var path = ""
    private var parentPath = ""
    private val dialog: AlertDialog

    init {
        val box = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            val p = Ui.dp(act, 16f); setPadding(p, Ui.dp(act, 8f), p, 0)
        }
        val nav = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        nav.addView(Button(act).apply { text = act.getString(R.string.up); isAllCaps = false; setOnClickListener { if (parentPath.isNotEmpty()) ls(parentPath) } })
        nav.addView(Button(act).apply { text = act.getString(R.string.home); isAllCaps = false; setOnClickListener { ls("") } })
        box.addView(nav)
        box.addView(pathView)
        val list = ListView(act).apply { this.adapter = this@RemoteFilesDialog.adapter }
        list.setOnItemClickListener { _, _, pos, _ ->
            val e = entries.getOrNull(pos) ?: return@setOnItemClickListener
            val full = join(e.str("name"))
            if (e["dir"] == true) ls(full) else onDownload(client.download(full), e.str("name"))
        }
        box.addView(list, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, Ui.dp(act, 380f)))
        dialog = AlertDialog.Builder(act).setTitle(R.string.remote_files).setView(box)
            .setNegativeButton(R.string.close, null).create()
    }

    private fun join(name: String): String {
        val win = path.contains('\\') || (path.length > 1 && path[1] == ':')
        return path.trimEnd('/', '\\') + (if (win) "\\" else "/") + name
    }

    fun show() { dialog.show(); ls("") }
    private fun ls(p: String) = client.sendJson(mapOf("t" to "ls", "path" to p))

    fun onMessage(m: Map<String, Any?>) {
        if (m.str("t") != "ls_result" || !dialog.isShowing) return
        path = m.str("path"); parentPath = m.str("parent")
        pathView.text = path
        entries.clear(); labels.clear()
        (m["entries"] as? List<*>)?.forEach { e ->
            @Suppress("UNCHECKED_CAST")
            val x = e as? Map<String, Any?> ?: return@forEach
            entries.add(x)
            labels.add(if (x["dir"] == true) "📁  ${x.str("name")}" else "📄  ${x.str("name")}   (${human(x.long("size"))})")
        }
        adapter.notifyDataSetChanged()
    }

    companion object {
        fun human(n: Long): String = when {
            n < 1024 -> "$n B"
            n < 1024 * 1024 -> "%.1f KB".format(n / 1024.0)
            n < 1024L * 1024 * 1024 -> "%.1f MB".format(n / 1048576.0)
            else -> "%.1f GB".format(n / 1073741824.0)
        }
    }
}

