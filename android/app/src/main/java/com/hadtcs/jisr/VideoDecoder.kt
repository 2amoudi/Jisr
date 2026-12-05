package com.hadtcs.jisr

import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Build
import android.view.Surface
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Hardware H.264 decoding straight onto the TextureView surface (low latency, low battery). */
class VideoDecoder(private val requestKeyFrame: () -> Unit) {
    private class Packet(val data: ByteArray, val key: Boolean)

    private val queue = LinkedBlockingQueue<Packet>(24)
    @Volatile private var running = true
    @Volatile private var surface: Surface? = null
    @Volatile private var reset = false
    @Volatile var videoW = 0; private set
    @Volatile var videoH = 0; private set
    private var codec: MediaCodec? = null
    private val info = MediaCodec.BufferInfo()
    private val thread = Thread({ loop() }, "jisr-decoder").apply { isDaemon = true }

    fun start() = thread.start()

    fun setSurface(s: Surface?) { surface = s; reset = true; if (s != null) requestKeyFrame() }

    fun setVideoSize(w: Int, h: Int) {
        if (w != videoW || h != videoH) { videoW = w; videoH = h; reset = true }
    }

    fun feed(data: ByteArray, off: Int, len: Int, key: Boolean) {
        if (!queue.offer(Packet(data.copyOfRange(off, off + len), key))) {
            queue.clear(); reset = true; requestKeyFrame()      // fell behind: restart from a key frame
        }
    }

    fun stop() { running = false; thread.interrupt() }

    private fun release() {
        try { codec?.stop() } catch (_: Exception) { }
        try { codec?.release() } catch (_: Exception) { }
        codec = null
    }

    private fun create(): MediaCodec? {
        val s = surface ?: return null
        val w = if (videoW > 0) videoW else 1920
        val h = if (videoH > 0) videoH else 1080
        val c = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        val f = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h)
        if (Build.VERSION.SDK_INT >= 30) f.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
        f.setInteger(MediaFormat.KEY_PRIORITY, 0)                 // real-time
        c.configure(f, s, null, 0)
        c.start()
        return c
    }

    private fun loop() {
        var waitingKey = true
        while (running) {
            val p = try { queue.poll(100, TimeUnit.MILLISECONDS) } catch (e: InterruptedException) { break }
            try {
                if (reset) { release(); reset = false; waitingKey = true }
                drain()
                if (p == null) continue
                if (codec == null) {
                    if (!p.key) { if (waitingKey) requestKeyFrame(); waitingKey = false; continue }
                    codec = create() ?: continue
                }
                val c = codec ?: continue
                val idx = c.dequeueInputBuffer(30_000)
                if (idx < 0) continue
                val buf = c.getInputBuffer(idx) ?: continue
                buf.clear()
                buf.put(p.data)
                c.queueInputBuffer(idx, 0, p.data.size, System.nanoTime() / 1000,
                    if (p.key) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0)
                drain()
            } catch (e: Exception) {
                release(); waitingKey = true
                requestKeyFrame()
            }
        }
        release()
    }

    private fun drain() {
        val c = codec ?: return
        while (true) {
            val out = c.dequeueOutputBuffer(info, 0)
            if (out >= 0) c.releaseOutputBuffer(out, true)          // render immediately
            else if (out == MediaCodec.INFO_TRY_AGAIN_LATER) return
        }
    }
}
