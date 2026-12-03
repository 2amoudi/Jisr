"""Wire protocol: X25519 key exchange authenticated with the pairing code,
then ChaCha20-Poly1305 encrypted frames.

Host -> guest stream: first frame is JSON {"name":..}, the rest are batches
of fixed 9-byte input packets.  Guest -> host: JSON messages.
Key codes on the wire are always Linux input-event codes.
"""
import hashlib
import hmac
import os
import socket
import struct
import threading

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"JISR"
VERSION = 1
TCP_PORT = 24850
UDP_PORT = 24851

PKT = struct.Struct("<Bii")
T_MOVE, T_BUTTON, T_WHEEL, T_KEY, T_RELEASE_ALL, T_PING = 1, 2, 3, 4, 5, 6

# Linux button codes used on the wire
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE, BTN_EXTRA = 0x110, 0x111, 0x112, 0x113, 0x114


class HandshakeError(Exception):
    pass


class AuthError(HandshakeError):
    pass


class VersionError(HandshakeError):
    pass


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("connection closed")
        buf += chunk
    return bytes(buf)


def normalize_code(code):
    return "".join(ch for ch in str(code) if ch.isdigit())


def _raw_pub(priv):
    return priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _derive(shared, code, transcript):
    okm = HKDF(algorithm=hashes.SHA256(), length=96,
               salt=hashlib.sha256(b"jisr-code:" + code.encode()).digest(),
               info=b"jisr/1" + transcript).derive(shared)
    return okm[:32], okm[32:64], okm[64:96]      # auth, host->guest, guest->host


def _mac(key, label):
    return hmac.new(key, label, hashlib.sha256).digest()


class Channel:
    """Encrypted, length-prefixed frames over a TCP socket."""

    def __init__(self, sock, send_key, recv_key):
        self.sock = sock
        self._tx = ChaCha20Poly1305(send_key)
        self._rx = ChaCha20Poly1305(recv_key)
        self._txn = 0
        self._rxn = 0
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            nonce = self._txn.to_bytes(12, "little")
            self._txn += 1
            ct = self._tx.encrypt(nonce, data, None)
            self.sock.sendall(struct.pack(">H", len(ct)) + ct)

    def recv(self):
        (n,) = struct.unpack(">H", recv_exact(self.sock, 2))
        ct = recv_exact(self.sock, n)
        nonce = self._rxn.to_bytes(12, "little")
        self._rxn += 1
        return self._rx.decrypt(nonce, ct, None)   # raises InvalidTag if tampered

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def host_handshake(sock, code):
    code = normalize_code(code)
    priv = X25519PrivateKey.generate()
    hpub = _raw_pub(priv)
    nonce = os.urandom(16)
    sock.sendall(MAGIC + bytes([VERSION]) + hpub + nonce)
    data = recv_exact(sock, 64)
    gpub, gmac = data[:32], data[32:]
    shared = priv.exchange(X25519PublicKey.from_public_bytes(gpub))
    auth, h2g, g2h = _derive(shared, code, hpub + nonce + gpub)
    if not hmac.compare_digest(gmac, _mac(auth, b"guest")):
        raise AuthError("wrong pairing code")
    sock.sendall(_mac(auth, b"host"))
    return Channel(sock, h2g, g2h)


def guest_handshake(sock, code):
    code = normalize_code(code)
    hello = recv_exact(sock, 53)
    if hello[:4] != MAGIC:
        raise HandshakeError("not a Jisr computer")
    if hello[4] != VERSION:
        raise VersionError("version mismatch")
    hpub, nonce = hello[5:37], hello[37:53]
    priv = X25519PrivateKey.generate()
    gpub = _raw_pub(priv)
    shared = priv.exchange(X25519PublicKey.from_public_bytes(hpub))
    auth, h2g, g2h = _derive(shared, code, hpub + nonce + gpub)
    sock.sendall(gpub + _mac(auth, b"guest"))
    try:
        hmac_host = recv_exact(sock, 32)
    except (ConnectionError, OSError):
        raise AuthError("rejected by main computer")
    if not hmac.compare_digest(hmac_host, _mac(auth, b"host")):
        raise AuthError("main computer failed verification")
    return Channel(sock, g2h, h2g)
