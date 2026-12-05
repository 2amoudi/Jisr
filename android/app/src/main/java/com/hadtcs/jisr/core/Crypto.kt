package com.hadtcs.jisr.core

import java.math.BigInteger
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/** Pure-Kotlin crypto matching the desktop app: X25519, ChaCha20-Poly1305, HKDF, PBKDF2. */
object Crypto {
    private val rnd = SecureRandom()
    fun random(n: Int) = ByteArray(n).also { rnd.nextBytes(it) }

    fun sha256(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(data)

    fun hmac(key: ByteArray, data: ByteArray): ByteArray {
        val m = Mac.getInstance("HmacSHA256")
        m.init(SecretKeySpec(if (key.isEmpty()) ByteArray(32) else key, "HmacSHA256"))
        return m.doFinal(data)
    }

    fun hkdf(ikm: ByteArray, salt: ByteArray, info: ByteArray, len: Int): ByteArray {
        val prk = hmac(salt, ikm)
        val out = ByteArray(len)
        var t = ByteArray(0)
        var pos = 0
        var counter = 1
        while (pos < len) {
            t = hmac(prk, t + info + byteArrayOf(counter.toByte()))
            val n = minOf(t.size, len - pos)
            System.arraycopy(t, 0, out, pos, n)
            pos += n
            counter++
        }
        return out
    }

    fun pbkdf2(password: String, salt: ByteArray, iterations: Int = 120_000): ByteArray {
        val spec = PBEKeySpec(password.toCharArray(), salt, iterations, 256)
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
    }

    // ------------------------------------------------------------------ X25519 (RFC 7748)
    private val P: BigInteger = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19))
    private val A24: BigInteger = BigInteger.valueOf(121665)

    private fun leToBig(b: ByteArray): BigInteger = BigInteger(1, b.reversedArray())
    private fun bigToLe(x: BigInteger): ByteArray {
        val be = x.toByteArray()
        val out = ByteArray(32)
        for (i in 0 until minOf(32, be.size)) out[i] = be[be.size - 1 - i]
        return out
    }

    fun x25519(scalar: ByteArray, u: ByteArray): ByteArray {
        val k = scalar.copyOf()
        k[0] = (k[0].toInt() and 248).toByte()
        k[31] = ((k[31].toInt() and 127) or 64).toByte()
        val uu = u.copyOf()
        uu[31] = (uu[31].toInt() and 127).toByte()
        val kk = leToBig(k)
        val x1 = leToBig(uu).mod(P)
        var x2 = BigInteger.ONE; var z2 = BigInteger.ZERO
        var x3 = x1; var z3 = BigInteger.ONE
        var swap = 0
        for (t in 254 downTo 0) {
            val kt = if (kk.testBit(t)) 1 else 0
            swap = swap xor kt
            if (swap == 1) { val a = x2; x2 = x3; x3 = a; val b = z2; z2 = z3; z3 = b }
            swap = kt
            val a = x2.add(z2).mod(P); val aa = a.multiply(a).mod(P)
            val b = x2.subtract(z2).mod(P); val bb = b.multiply(b).mod(P)
            val e = aa.subtract(bb).mod(P)
            val c = x3.add(z3).mod(P); val d = x3.subtract(z3).mod(P)
            val da = d.multiply(a).mod(P); val cb = c.multiply(b).mod(P)
            x3 = da.add(cb).mod(P).pow(2).mod(P)
            z3 = x1.multiply(da.subtract(cb).mod(P).pow(2)).mod(P)
            x2 = aa.multiply(bb).mod(P)
            z2 = e.multiply(aa.add(A24.multiply(e))).mod(P)
        }
        if (swap == 1) { x2 = x3; z2 = z3 }
        return bigToLe(x2.multiply(z2.modPow(P.subtract(BigInteger.valueOf(2)), P)).mod(P))
    }

    private val BASE = ByteArray(32).also { it[0] = 9 }
    fun x25519Public(priv: ByteArray) = x25519(priv, BASE)
}

/** ChaCha20-Poly1305 AEAD (RFC 8439), no associated data (same as the desktop app). */
class ChaChaPoly(private val key: ByteArray) {
    private val k = IntArray(8) { leInt(key, it * 4) }
    private val block = IntArray(16)
    private val state = IntArray(16)
    private val ks = ByteArray(64)

    private fun chachaBlock(counter: Int, nonce: IntArray) {
        state[0] = 0x61707865; state[1] = 0x3320646e; state[2] = 0x79622d32; state[3] = 0x6b206574
        for (i in 0 until 8) state[4 + i] = k[i]
        state[12] = counter; state[13] = nonce[0]; state[14] = nonce[1]; state[15] = nonce[2]
        System.arraycopy(state, 0, block, 0, 16)
        val x = block
        repeat(10) {
            qr(x, 0, 4, 8, 12); qr(x, 1, 5, 9, 13); qr(x, 2, 6, 10, 14); qr(x, 3, 7, 11, 15)
            qr(x, 0, 5, 10, 15); qr(x, 1, 6, 11, 12); qr(x, 2, 7, 8, 13); qr(x, 3, 4, 9, 14)
        }
        for (i in 0 until 16) {
            val v = x[i] + state[i]
            ks[i * 4] = v.toByte(); ks[i * 4 + 1] = (v ushr 8).toByte()
            ks[i * 4 + 2] = (v ushr 16).toByte(); ks[i * 4 + 3] = (v ushr 24).toByte()
        }
    }

    private fun qr(x: IntArray, a: Int, b: Int, c: Int, d: Int) {
        x[a] += x[b]; x[d] = Integer.rotateLeft(x[d] xor x[a], 16)
        x[c] += x[d]; x[b] = Integer.rotateLeft(x[b] xor x[c], 12)
        x[a] += x[b]; x[d] = Integer.rotateLeft(x[d] xor x[a], 8)
        x[c] += x[d]; x[b] = Integer.rotateLeft(x[b] xor x[c], 7)
    }

    private fun xor(nonce: IntArray, data: ByteArray, off: Int, len: Int, out: ByteArray, outOff: Int) {
        var counter = 1
        var pos = 0
        while (pos < len) {
            chachaBlock(counter++, nonce)
            val n = minOf(64, len - pos)
            for (i in 0 until n) out[outOff + pos + i] = (data[off + pos + i].toInt() xor ks[i].toInt()).toByte()
            pos += n
        }
    }

    private fun polyKey(nonce: IntArray): ByteArray { chachaBlock(0, nonce); return ks.copyOf(32) }

    fun encrypt(nonce12: ByteArray, plain: ByteArray): ByteArray {
        val n = IntArray(3) { leInt(nonce12, it * 4) }
        val out = ByteArray(plain.size + 16)
        xor(n, plain, 0, plain.size, out, 0)
        val tag = Poly1305.mac(polyKey(n), out, 0, plain.size)
        System.arraycopy(tag, 0, out, plain.size, 16)
        return out
    }

    fun decrypt(nonce12: ByteArray, sealed: ByteArray): ByteArray {
        if (sealed.size < 16) throw SecurityException("short frame")
        val n = IntArray(3) { leInt(nonce12, it * 4) }
        val len = sealed.size - 16
        val tag = Poly1305.mac(polyKey(n), sealed, 0, len)
        var diff = 0
        for (i in 0 until 16) diff = diff or (tag[i].toInt() xor sealed[len + i].toInt())
        if (diff != 0) throw SecurityException("bad tag")
        val out = ByteArray(len)
        xor(n, sealed, 0, len, out, 0)
        return out
    }

    companion object {
        fun leInt(b: ByteArray, o: Int) =
            (b[o].toInt() and 0xff) or ((b[o + 1].toInt() and 0xff) shl 8) or
                ((b[o + 2].toInt() and 0xff) shl 16) or ((b[o + 3].toInt() and 0xff) shl 24)
    }
}

/** Poly1305 (poly1305-donna, 26-bit limbs) over ciphertext with RFC 8439 AEAD padding/lengths. */
object Poly1305 {
    fun mac(key: ByteArray, ct: ByteArray, off: Int, len: Int): ByteArray {
        val t0 = ChaChaPoly.leInt(key, 0).toLong() and 0xffffffffL
        val t1 = ChaChaPoly.leInt(key, 4).toLong() and 0xffffffffL
        val t2 = ChaChaPoly.leInt(key, 8).toLong() and 0xffffffffL
        val t3 = ChaChaPoly.leInt(key, 12).toLong() and 0xffffffffL
        val r0 = t0 and 0x3ffffff
        val r1 = ((t0 ushr 26) or (t1 shl 6)) and 0x3ffff03
        val r2 = ((t1 ushr 20) or (t2 shl 12)) and 0x3ffc0ff
        val r3 = ((t2 ushr 14) or (t3 shl 18)) and 0x3f03fff
        val r4 = (t3 ushr 8) and 0x00fffff
        val s1 = r1 * 5; val s2 = r2 * 5; val s3 = r3 * 5; val s4 = r4 * 5
        var h0 = 0L; var h1 = 0L; var h2 = 0L; var h3 = 0L; var h4 = 0L
        val buf = ByteArray(16)

        fun blockMul(b: ByteArray, hibit: Long) {
            val m0 = ChaChaPoly.leInt(b, 0).toLong() and 0xffffffffL
            val m1 = ChaChaPoly.leInt(b, 4).toLong() and 0xffffffffL
            val m2 = ChaChaPoly.leInt(b, 8).toLong() and 0xffffffffL
            val m3 = ChaChaPoly.leInt(b, 12).toLong() and 0xffffffffL
            h0 += m0 and 0x3ffffff
            h1 += ((m0 ushr 26) or (m1 shl 6)) and 0x3ffffff
            h2 += ((m1 ushr 20) or (m2 shl 12)) and 0x3ffffff
            h3 += ((m2 ushr 14) or (m3 shl 18)) and 0x3ffffff
            h4 += (m3 ushr 8) or hibit
            val d0 = h0 * r0 + h1 * s4 + h2 * s3 + h3 * s2 + h4 * s1
            var d1 = h0 * r1 + h1 * r0 + h2 * s4 + h3 * s3 + h4 * s2
            var d2 = h0 * r2 + h1 * r1 + h2 * r0 + h3 * s4 + h4 * s3
            var d3 = h0 * r3 + h1 * r2 + h2 * r1 + h3 * r0 + h4 * s4
            var d4 = h0 * r4 + h1 * r3 + h2 * r2 + h3 * r1 + h4 * r0
            var c = d0 ushr 26; h0 = d0 and 0x3ffffff
            d1 += c; c = d1 ushr 26; h1 = d1 and 0x3ffffff
            d2 += c; c = d2 ushr 26; h2 = d2 and 0x3ffffff
            d3 += c; c = d3 ushr 26; h3 = d3 and 0x3ffffff
            d4 += c; c = d4 ushr 26; h4 = d4 and 0x3ffffff
            h0 += c * 5; c = h0 ushr 26; h0 = h0 and 0x3ffffff
            h1 += c
        }

        // ciphertext, zero padded to 16
        var p = 0
        while (p + 16 <= len) { System.arraycopy(ct, off + p, buf, 0, 16); blockMul(buf, 1L shl 24); p += 16 }
        if (p < len) {
            java.util.Arrays.fill(buf, 0); System.arraycopy(ct, off + p, buf, 0, len - p)
            blockMul(buf, 1L shl 24)
        }
        // lengths block: aad length (0) || ciphertext length, both 64-bit LE
        java.util.Arrays.fill(buf, 0)
        var l = len.toLong()
        for (i in 8 until 16) { buf[i] = l.toByte(); l = l ushr 8 }
        blockMul(buf, 1L shl 24)

        // final reduction
        var c = h1 ushr 26; h1 = h1 and 0x3ffffff
        h2 += c; c = h2 ushr 26; h2 = h2 and 0x3ffffff
        h3 += c; c = h3 ushr 26; h3 = h3 and 0x3ffffff
        h4 += c; c = h4 ushr 26; h4 = h4 and 0x3ffffff
        h0 += c * 5; c = h0 ushr 26; h0 = h0 and 0x3ffffff
        h1 += c
        var g0 = h0 + 5; c = g0 ushr 26; g0 = g0 and 0x3ffffff
        var g1 = h1 + c; c = g1 ushr 26; g1 = g1 and 0x3ffffff
        var g2 = h2 + c; c = g2 ushr 26; g2 = g2 and 0x3ffffff
        var g3 = h3 + c; c = g3 ushr 26; g3 = g3 and 0x3ffffff
        val g4 = h4 + c - (1L shl 26)
        if (g4 >= 0) { h0 = g0; h1 = g1; h2 = g2; h3 = g3; h4 = g4 }
        val f0 = (h0 or (h1 shl 26)) and 0xffffffffL
        val f1 = ((h1 ushr 6) or (h2 shl 20)) and 0xffffffffL
        val f2 = ((h2 ushr 12) or (h3 shl 14)) and 0xffffffffL
        val f3 = ((h3 ushr 18) or (h4 shl 8)) and 0xffffffffL
        val k0 = ChaChaPoly.leInt(key, 16).toLong() and 0xffffffffL
        val k1 = ChaChaPoly.leInt(key, 20).toLong() and 0xffffffffL
        val k2 = ChaChaPoly.leInt(key, 24).toLong() and 0xffffffffL
        val k3 = ChaChaPoly.leInt(key, 28).toLong() and 0xffffffffL
        var acc = f0 + k0
        val out = ByteArray(16)
        fun put(i: Int, v: Long) { out[i] = v.toByte(); out[i + 1] = (v ushr 8).toByte(); out[i + 2] = (v ushr 16).toByte(); out[i + 3] = (v ushr 24).toByte() }
        put(0, acc); acc = f1 + k1 + (acc ushr 32)
        put(4, acc); acc = f2 + k2 + (acc ushr 32)
        put(8, acc); acc = f3 + k3 + (acc ushr 32)
        put(12, acc)
        return out
    }
}
