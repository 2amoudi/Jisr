package com.hadtcs.jisr

import android.content.Context
import android.os.Build
import com.hadtcs.jisr.core.MiniJson
import kotlin.random.Random

/** Settings, recent connections and remembered password keys. */
class Prefs(ctx: Context) {
    private val p = ctx.getSharedPreferences("jisr", Context.MODE_PRIVATE)

    var server: String
        get() = p.getString("server", DEFAULT_SERVER) ?: DEFAULT_SERVER
        set(v) = p.edit().putString("server", v.trim()).apply()

    val deviceId: String
        get() = p.getString("device_id", null) ?: (100_000_000 + Random.nextInt(900_000_000)).toString()
            .also { p.edit().putString("device_id", it).apply() }

    val deviceName: String get() = (Build.MANUFACTURER.replaceFirstChar { it.uppercase() } + " " + Build.MODEL).take(40)

    var quality: String
        get() = p.getString("quality", "balanced") ?: "balanced"
        set(v) = p.edit().putString("quality", v).apply()

    var directMode: Boolean
        get() = p.getBoolean("direct_mode", false)
        set(v) = p.edit().putBoolean("direct_mode", v).apply()

    data class Recent(val id: String, val name: String)

    fun recent(): List<Recent> = try {
        (MiniJson.parse(p.getString("recent", "[]") ?: "[]") as? List<*>)?.mapNotNull {
            (it as? Map<*, *>)?.let { m -> Recent(m["id"].toString(), (m["name"] ?: "").toString()) }
        } ?: emptyList()
    } catch (e: Exception) { emptyList() }

    fun addRecent(id: String, name: String) {
        val list = listOf(Recent(id, name)) + recent().filter { it.id != id }
        p.edit().putString("recent", MiniJson.write(list.take(15).map { mapOf("id" to it.id, "name" to it.name) })).apply()
    }

    fun savedKey(id: String): Pair<String, String>? =
        p.getString("key_$id", null)?.split(":")?.takeIf { it.size == 2 }?.let { it[0] to it[1] }

    fun saveKey(id: String, salt: String, key: String) = p.edit().putString("key_$id", "$salt:$key").apply()
    fun forgetKey(id: String) = p.edit().remove("key_$id").apply()

    companion object {
        const val DEFAULT_SERVER = "jisr.hadtcs.com"
    }
}
