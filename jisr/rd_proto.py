"""Remote-desktop protocol (end-to-end encrypted, works direct or through the relay).

Handshake
  viewer -> host : b"JRD1" + viewer_pub(32)
  host   -> viewer: b"JRD1" + host_pub(32) + salt(16) + flags(1)   (flags bit0 = has password)
  keys = HKDF(X25519 shared, transcript)
  viewer -> host : {"t":"auth", "name", "id", "proof"}   proof = HMAC(pw_key, transcript) or null
  host   -> viewer: {"t":"auth_ok", "w", "h", "name", "os"} | {"t":"auth_fail", "reason"}
Messages afterwards: 1 type byte + payload.
"""
import hashlib
import hmac
import json
import os
import struct
import threading

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .protocol import recv_exact

RD_MAGIC = b"JRD1"
RD_PORT = 24852          # direct (LAN) connections
RELAY_PORT = 21116       # relay / ID server

# host -> viewer
M_VIDEO = 0x01           # flags(1) + h264 packet
M_JSON = 0x02            # control / info / file-protocol messages
M_FILE = 0x03            # tid(4) + chunk
M_VIDEO2 = 0x04          # flags(1) + seq(4) + h264 packet  (viewers that send acks)
# viewer -> host
M_INPUT = 0x20           # n * 9-byte input packets (protocol.PKT)
M_ACK = 0x21             # seq(4): frame displayed - lets the host bound the latency
MAX_IN_FLIGHT = 2


class AuthFailed(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def password_key(password, salt):
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=120_000).derive(password.encode("utf-8"))


def new_password_record(password):
    salt = os.urandom(16)
    return {"salt": salt.hex(), "key": password_key(password, salt).hex()}


def _raw(priv):
    return priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _derive(shared, transcript):
    okm = HKDF(algorithm=hashes.SHA256(), length=64, salt=b"jisr-remote",
               info=b"jrd/1" + transcript).derive(shared)
    return okm[:32], okm[32:]      # viewer->host, host->viewer


class RDChannel:
    """Encrypted frames with 4-byte length (video key-frames can exceed 64 KB)."""

    MAX = 32 * 1024 * 1024

    def __init__(self, sock, send_key, recv_key, transcript):
        self.sock = sock
        self.transcript = hashlib.sha256(transcript).digest()
        self._tx, self._rx = ChaCha20Poly1305(send_key), ChaCha20Poly1305(recv_key)
        self._txn = self._rxn = 0
        self._lock = threading.Lock()
        self.bytes_out = 0

    def send(self, mtype, payload=b""):
        with self._lock:
            nonce = self._txn.to_bytes(12, "little")
            self._txn += 1
            ct = self._tx.encrypt(nonce, bytes([mtype]) + payload, None)
            self.sock.sendall(struct.pack(">I", len(ct)) + ct)
            self.bytes_out += len(ct) + 4

    def send_json(self, obj):
        self.send(M_JSON, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def recv(self):
        (n,) = struct.unpack(">I", recv_exact(self.sock, 4))
        if n > self.MAX:
            raise ConnectionError("frame too large")
        ct = recv_exact(self.sock, n)
        nonce = self._rxn.to_bytes(12, "little")
        self._rxn += 1
        data = self._rx.decrypt(nonce, ct, None)
        return data[0], data[1:]

    def close(self):
        import socket
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def host_handshake(sock, has_password, salt):
    data = recv_exact(sock, 36)
    if data[:4] != RD_MAGIC:
        raise ConnectionError("not a Jisr viewer")
    vpub = data[4:]
    priv = X25519PrivateKey.generate()
    hpub = _raw(priv)
    hello = RD_MAGIC + hpub + salt + bytes([1 if has_password else 0])
    sock.sendall(hello)
    shared = priv.exchange(X25519PublicKey.from_public_bytes(vpub))
    transcript = data + hello
    v2h, h2v = _derive(shared, transcript)
    return RDChannel(sock, h2v, v2h, transcript)


def viewer_handshake(sock):
    priv = X25519PrivateKey.generate()
    first = RD_MAGIC + _raw(priv)
    sock.sendall(first)
    hello = recv_exact(sock, 53)
    if hello[:4] != RD_MAGIC:
        raise ConnectionError("not a Jisr computer")
    hpub, salt, flags = hello[4:36], hello[36:52], hello[52]
    shared = priv.exchange(X25519PublicKey.from_public_bytes(hpub))
    transcript = first + hello
    v2h, h2v = _derive(shared, transcript)
    return RDChannel(sock, v2h, h2v, transcript), salt, bool(flags & 1)


def proof(key, transcript_hash):
    return hmac.new(key, b"jrd-auth" + transcript_hash, hashlib.sha256).hexdigest()


def check_proof(record, transcript_hash, given):
    if not record or not given:
        return False
    expected = proof(bytes.fromhex(record["key"]), transcript_hash)
    return hmac.compare_digest(expected, str(given))
