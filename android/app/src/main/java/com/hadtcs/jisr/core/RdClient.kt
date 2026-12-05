package com.hadtcs.jisr.core

import java.io.DataInputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/** Same wire protocol as the desktop app (jisr/rd_proto.py). */
object Proto {
    val MAGIC = "JRD1".toByteArray()
    const val RD_PORT = 24852
    const val RELAY_PORT = 21116
    const val UDP_PORT = 24851
    const val M_VIDEO = 0x01
    const val M_JSON = 0x02
    const val M_FILE = 0x03
    const val M_VIDEO2 = 0x04
    const val M_INPUT = 0x20
    const val M_ACK = 0x21
    const val T_MOVE = 1; const val T_BUTTON = 2; const val T_WHEEL = 3; const val T_KEY = 4
    const val T_RELEASE_ALL = 5
    const val BTN_LEFT = 0x110; const val BTN_RIGHT = 0x111; const val BTN_MIDDLE = 0x112

    fun packet(t: Int, a: Int, b: Int): ByteArray {
        val p = ByteArray(9); p[0] = t.toByte()
        for (i in 0 until 4) { p[1 + i] = (a ushr (8 * i)).toByte(); p[5 + i] = (b ushr (8 * i)).toByte() }
        return p
    }
}

class ConnectFailed(val reason: String) : Exception(reason)

/** Encrypted frames with a 4-byte length, nonce = 12-byte little-endian counter. */
class Channel(val sock: Socket, sendKey: ByteArray, recvKey: ByteArray, transcript: ByteArray) {
    val transcriptHash: ByteArray = Crypto.sha256(transcript)
    private val tx = ChaChaPoly(sendKey)
    private val rx = ChaChaPoly(recvKey)
    private var txn = 0L
    private var rxn = 0L
    private val out: OutputStream = sock.getOutputStream()
    private val inp = DataInputStream(sock.getInputStream().buffered(256 * 1024))
    private val lock = Any()

    private fun nonce(n: Long) = ByteArray(12).also { for (i in 0 until 8) it[i] = (n ushr (8 * i)).toByte() }

    fun send(type: Int, payload: ByteArray) {
        synchronized(lock) {
            val plain = ByteArray(payload.size + 1); plain[0] = type.toByte()
            System.arraycopy(payload, 0, plain, 1, payload.size)
            val ct = tx.encrypt(nonce(txn++), plain)
            val frame = ByteArray(4 + ct.size)
            frame[0] = (ct.size ushr 24).toByte(); frame[1] = (ct.size ushr 16).toByte()
            frame[2] = (ct.size ushr 8).toByte(); frame[3] = ct.size.toByte()
            System.arraycopy(ct, 0, frame, 4, ct.size)
            out.write(frame); out.flush()
        }
    }

    fun sendJson(m: Map<String, Any?>) = send(Proto.M_JSON, MiniJson.write(m).toByteArray())

    /** returns plain = type byte + payload */
    fun recv(): ByteArray {
        val n = inp.readInt()
        if (n < 16 || n > 32 * 1024 * 1024) throw java.io.IOException("bad frame")
        val ct = ByteArray(n); inp.readFully(ct)
        return rx.decrypt(nonce(rxn++), ct)
    }

    fun close() { try { sock.close() } catch (_: Exception) {} }
}

/** LAN discovery: remote-desktop hosts broadcast {"app":"jisr-rd",...} on UDP 24851. */
class LanDiscovery {
    data class Host(val id: String, val ip: String, val port: Int, val name: String, val os: String, val seen: Long)
    val hosts = ConcurrentHashMap<String, Host>()
    @Volatile private var running = false
    private var sock: DatagramSocket? = null

    fun start() {
        if (running) return
        running = true
        Thread {
            try {
                val s = DatagramSocket(null); s.reuseAddress = true; s.broadcast = true
                s.bind(InetSocketAddress(Proto.UDP_PORT)); sock = s
                val buf = ByteArray(2048)
                while (running) {
                    val p = DatagramPacket(buf, buf.size)
                    s.receive(p)
                    val m = try { MiniJson.obj(String(p.data, 0, p.length)) } catch (e: Exception) { continue }
                    if (m.str("app") != "jisr-rd") continue
                    val id = m.str("id")
                    hosts[id] = Host(id, p.address.hostAddress ?: continue, m.int("port").takeIf { it > 0 } ?: Proto.RD_PORT,
                        m.str("name"), m.str("os"), System.currentTimeMillis())
                }
            } catch (_: Exception) { }
        }.apply { isDaemon = true }.start()
    }

    fun stop() { running = false; try { sock?.close() } catch (_: Exception) {} }
    fun current(): List<Host> = hosts.values.filter { System.currentTimeMillis() - it.seen < 7000 }.sortedBy { it.name.lowercase() }
    fun lookup(id: String) = hosts[id]?.takeIf { System.currentTimeMillis() - it.seen < 7000 }
}

class RdClient(
    target: String,
    private val password: String?,
    private val savedSalt: String?,
    private val savedKey: String?,
    private val server: String,
    private val myName: String,
    private val myId: String,
    private val lan: LanDiscovery?,
    private val listener: Listener,
) {
    interface Listener {
        fun onStatus(state: String, info: Map<String, Any?>?)       // connecting|waiting|connected|failed|closed
        fun onVideo(data: ByteArray, off: Int, len: Int, key: Boolean)  // network thread
        fun onMessage(msg: Map<String, Any?>)
        fun onDownloadData(tid: Int, data: ByteArray, off: Int, len: Int)
        fun onStats(fps: Int, kbps: Int, rtt: Int, route: String)
        fun onSavePassword(saltHex: String, keyHex: String)
    }

    val target = target.replace(" ", "").trim()
    @Volatile var chan: Channel? = null
    @Volatile var route = ""
    @Volatile var info: Map<String, Any?> = emptyMap()
    private val alive = AtomicBoolean(true)
    private val inputQ = LinkedBlockingQueue<ByteArray>()
    @Volatile private var frames = 0
    @Volatile private var rxBytes = 0L
    @Volatile private var rtt = 0
    private var nextTid = 1

    fun start() = Thread({ run() }, "jisr-net").apply { isDaemon = true }.start()

    // ------------------------------------------------------------------ connect
    private fun parseServer(): Pair<String, Int>? {
        val s = server.trim()
        if (s.isEmpty()) return null
        val i = s.lastIndexOf(':')
        return if (i > 0 && s.count { it == ':' } == 1) s.substring(0, i) to s.substring(i + 1).toInt() else s to Proto.RELAY_PORT
    }

    private fun connect(host: String, port: Int, timeoutMs: Int): Socket {
        val s = Socket()
        s.connect(InetSocketAddress(host, port), timeoutMs)
        s.tcpNoDelay = true
        return s
    }

    private fun readLine(s: Socket, timeoutMs: Int): String {
        s.soTimeout = timeoutMs
        val inp = s.getInputStream(); val sb = StringBuilder()
        while (true) { val c = inp.read(); if (c < 0 || c == '\n'.code) break; sb.append(c.toChar()) }
        return sb.toString()
    }

    private fun raceDirect(cands: List<Pair<String, Int>>): Socket? {
        if (cands.isEmpty()) return null
        val q = LinkedBlockingQueue<Any>()
        for ((ip, port) in cands) Thread {
            try { q.put(connect(ip, port, 2000)) } catch (e: Exception) { q.put(e) }
        }.apply { isDaemon = true }.start()
        var winner: Socket? = null
        repeat(cands.size) {
            val r = q.poll(2600, TimeUnit.MILLISECONDS) ?: return winner
            if (r is Socket) { if (winner == null) winner = r else r.close() }
            if (winner != null) {
                Thread { repeat(cands.size - it - 1) { (q.poll(3, TimeUnit.SECONDS) as? Socket)?.close() } }.start()
                return winner
            }
        }
        return winner
    }

    private fun open(): Socket {
        val t = target
        if (t.length == 9 && t.all { it.isDigit() }) {
            lan?.lookup(t)?.let { h ->
                try { route = "lan"; return connect(h.ip, h.port, 3000) } catch (_: Exception) {}
            }
            val (sh, sp) = parseServer() ?: throw ConnectFailed("no_server")
            // 1) ask the server for direct addresses and race them
            try {
                val s = try { connect(sh, sp, 8000) } catch (e: Exception) { throw ConnectFailed("server_unreachable") }
                s.getOutputStream().write((MiniJson.write(mapOf("t" to "lookup", "id" to t)) + "\n").toByteArray())
                val m = MiniJson.obj(readLine(s, 8000)); s.close()
                if (m.str("t") == "offline") throw ConnectFailed("offline")
                val cands = (m["list"] as? List<*>)?.mapNotNull { c ->
                    (c as? List<*>)?.takeIf { it.size == 2 }?.let { it[0].toString() to (it[1] as Number).toInt() }
                } ?: emptyList()
                raceDirect(cands)?.let { route = "p2p"; return it }
            } catch (e: ConnectFailed) { throw e } catch (_: Exception) { }
            // 2) relay through the server
            val s = try { connect(sh, sp, 10000) } catch (e: Exception) { throw ConnectFailed("server_unreachable") }
            s.getOutputStream().write((MiniJson.write(mapOf("t" to "connect", "id" to t)) + "\n").toByteArray())
            val reply = try { MiniJson.obj(readLine(s, 25000)) } catch (e: Exception) { emptyMap() }
            if (reply.str("t") != "ok") { s.close(); throw ConnectFailed("offline") }
            route = "relay"
            return s
        }
        val i = t.lastIndexOf(':')
        val (h, p) = if (i > 0) t.substring(0, i) to t.substring(i + 1).toInt() else t to Proto.RD_PORT
        route = "lan"
        return try { connect(h, p, 6000) } catch (e: Exception) { throw ConnectFailed("offline") }
    }

    private fun handshake(sock: Socket): Triple<Channel, ByteArray, Boolean> {
        val priv = Crypto.random(32)
        val first = Proto.MAGIC + Crypto.x25519Public(priv)
        sock.getOutputStream().write(first)
        val hello = ByteArray(53)
        DataInputStream(sock.getInputStream()).readFully(hello)
        if (!hello.copyOfRange(0, 4).contentEquals(Proto.MAGIC)) throw ConnectFailed("network")
        val hpub = hello.copyOfRange(4, 36); val salt = hello.copyOfRange(36, 52)
        val shared = Crypto.x25519(priv, hpub)
        val transcript = first + hello
        val okm = Crypto.hkdf(shared, "jisr-remote".toByteArray(), "jrd/1".toByteArray() + transcript, 64)
        val ch = Channel(sock, okm.copyOfRange(0, 32), okm.copyOfRange(32, 64), transcript)
        return Triple(ch, salt, (hello[52].toInt() and 1) == 1)
    }

    private fun run() {
        try {
            listener.onStatus("connecting", null)
            val sock = open()
            sock.receiveBufferSize = 1024 * 1024
            sock.soTimeout = 45000
            val (ch, salt, hasPw) = handshake(sock)
            chan = ch
            val saltHex = salt.joinToString("") { "%02x".format(it) }
            var key: ByteArray? = null
            if (!password.isNullOrEmpty()) key = Crypto.pbkdf2(password, salt)
            else if (hasPw && savedKey != null && savedSalt == saltHex) key = savedKey.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
            val proof = key?.let { Crypto.hmac(it, "jrd-auth".toByteArray() + ch.transcriptHash).joinToString("") { b -> "%02x".format(b) } }
            ch.sendJson(mapOf("t" to "auth", "name" to myName, "id" to myId, "proof" to proof,
                "caps" to listOf("ack", "text")))
            while (true) {
                val p = ch.recv()
                if (p[0].toInt() != Proto.M_JSON) continue
                val m = MiniJson.obj(String(p, 1, p.size - 1))
                when (m.str("t")) {
                    "waiting" -> listener.onStatus("waiting", null)
                    "auth_fail" -> throw ConnectFailed(m.str("reason").ifEmpty { "denied" })
                    "auth_ok" -> {
                        if (route == "p2p" && m.str("id") != target) throw ConnectFailed("network")
                        info = m; break
                    }
                }
            }
            if (key != null && !password.isNullOrEmpty()) listener.onSavePassword(saltHex, key.joinToString("") { "%02x".format(it) })
            sock.soTimeout = 30000
            listener.onStatus("connected", info + ("route" to route))
            Thread({ sender() }, "jisr-send").apply { isDaemon = true }.start()
            Thread({ pinger() }, "jisr-ping").apply { isDaemon = true }.start()
            ch.sendJson(mapOf("t" to "keyframe"))
            recvLoop(ch)
        } catch (e: ConnectFailed) {
            if (alive.get()) listener.onStatus("failed", mapOf("reason" to e.reason))
        } catch (e: Exception) {
            if (alive.get()) listener.onStatus(if (info.isEmpty()) "failed" else "closed", mapOf("reason" to "network"))
        } finally {
            close()
        }
    }

    private fun recvLoop(ch: Channel) {
        while (alive.get()) {
            val p = ch.recv()
            rxBytes += p.size + 20
            when (p[0].toInt()) {
                Proto.M_VIDEO2 -> {
                    listener.onVideo(p, 6, p.size - 6, p[1].toInt() and 1 == 1)
                    frames++
                    ch.send(Proto.M_ACK, p.copyOfRange(2, 6))        // bounded latency
                }
                Proto.M_VIDEO -> { listener.onVideo(p, 2, p.size - 2, p[1].toInt() and 1 == 1); frames++ }
                Proto.M_JSON -> {
                    val m = MiniJson.obj(String(p, 1, p.size - 1))
                    if (m.str("t") == "pong") rtt = ((System.nanoTime() / 1_000_000) - m.long("ts")).toInt()
                    else listener.onMessage(m)
                }
                Proto.M_FILE -> {
                    val tid = ((p[1].toInt() and 0xff) shl 24) or ((p[2].toInt() and 0xff) shl 16) or
                        ((p[3].toInt() and 0xff) shl 8) or (p[4].toInt() and 0xff)
                    listener.onDownloadData(tid, p, 5, p.size - 5)
                }
            }
        }
    }

    // ------------------------------------------------------------------ send
    fun sendInput(t: Int, a: Int = 0, b: Int = 0) { if (alive.get()) inputQ.offer(Proto.packet(t, a, b)) }

    fun sendJson(m: Map<String, Any?>) {
        val c = chan ?: return
        Thread { try { c.sendJson(m) } catch (_: Exception) { close() } }.start()
    }

    private fun sender() {
        val ch = chan ?: return
        try {
            while (alive.get()) {
                val first = inputQ.poll(500, TimeUnit.MILLISECONDS) ?: continue
                val items = arrayListOf(first); inputQ.drainTo(items, 200)
                val out = java.io.ByteArrayOutputStream()
                var lastMove: ByteArray? = null
                for (it in items) {
                    if (it[0].toInt() == Proto.T_MOVE) { lastMove = it; continue }
                    lastMove?.let { m -> out.write(m); lastMove = null }
                    out.write(it)
                }
                lastMove?.let { out.write(it) }
                ch.send(Proto.M_INPUT, out.toByteArray())
            }
        } catch (_: Exception) { close() }
    }

    private fun pinger() {
        var lastF = 0; var lastB = 0L; var lastT = System.nanoTime()
        while (alive.get()) {
            try { Thread.sleep(1000) } catch (_: InterruptedException) { return }
            try { chan?.sendJson(mapOf("t" to "ping", "ts" to System.nanoTime() / 1_000_000)) } catch (_: Exception) { close(); return }
            val now = System.nanoTime(); val dt = (now - lastT) / 1e9
            listener.onStats(((frames - lastF) / dt).toInt(), ((rxBytes - lastB) * 8 / dt / 1000).toInt(), rtt, route)
            lastF = frames; lastB = rxBytes; lastT = now
        }
    }

    // ------------------------------------------------------------------ files
    fun upload(name: String, size: Long, input: InputStream, progress: (Int) -> Unit) {
        val ch = chan ?: return
        val tid = nextTid++
        Thread {
            try {
                ch.sendJson(mapOf("t" to "put_begin", "tid" to tid, "name" to name, "size" to size))
                val buf = ByteArray(128 * 1024); var sent = 0L; var lastPct = -1
                input.use { inp ->
                    while (alive.get()) {
                        val n = inp.read(buf); if (n <= 0) break
                        val chunk = ByteArray(4 + n)
                        chunk[0] = (tid ushr 24).toByte(); chunk[1] = (tid ushr 16).toByte(); chunk[2] = (tid ushr 8).toByte(); chunk[3] = tid.toByte()
                        System.arraycopy(buf, 0, chunk, 4, n)
                        ch.send(Proto.M_FILE, chunk); sent += n
                        val pct = if (size > 0) (sent * 100 / size).toInt() else 100
                        if (pct != lastPct) { progress(pct); lastPct = pct }
                    }
                }
                ch.sendJson(mapOf("t" to "put_end", "tid" to tid))
            } catch (_: Exception) { }
        }.start()
    }

    fun download(remotePath: String): Int {
        val tid = 100000 + nextTid++
        sendJson(mapOf("t" to "get", "tid" to tid, "path" to remotePath))
        return tid
    }

    fun close() {
        if (!alive.getAndSet(false)) return
        chan?.close()
        listener.onStatus("closed", null)
    }

    val isAlive get() = alive.get()
}
