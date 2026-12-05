"""Remote-desktop host service: lets other computers view and control this one."""
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time

from .p2p import UPnP, is_private, local_ipv4
from .protocol import PKT, T_MOVE
from .rd_files import CHUNK, Incoming, downloads_dir, list_dir, pack_chunk, unpack_chunk
from .rd_proto import (M_ACK, M_FILE, M_INPUT, M_JSON, M_VIDEO, M_VIDEO2, MAX_IN_FLIGHT, RD_PORT,
                       RELAY_PORT, check_proof, host_handshake)

log = logging.getLogger("jisr.rd.host")
IS_WIN = sys.platform == "win32"


def _thread(fn, *a):
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    return t


def parse_server(addr):
    addr = (addr or "").strip()
    if not addr:
        return None
    if addr.count(":") == 1:
        h, p = addr.split(":")
        return h.strip(), int(p)
    return addr, RELAY_PORT


class LineReader:
    """Reads newline-terminated messages; readline() returns None on timeout, b"" on EOF."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def readline(self, timeout):
        self.sock.settimeout(timeout)
        while b"\n" not in self.buf:
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                return None
            if not data:
                return b""
            self.buf += data
        line, self.buf = self.buf.split(b"\n", 1)
        return line + b"\n"


# ====================================================================== session
class HostSession:
    def __init__(self, service, sock, origin):
        self.svc = service
        self.sock = sock
        self.origin = origin
        self.chan = None
        self.alive = True
        self.viewer_name = "?"
        self.viewer_id = ""
        self.quality = "balanced"
        self.keyframe = threading.Event()
        self.wake = threading.Event()         # set on input / ack: capture right away
        self.caps = set()
        self.seq = 0
        self.acked = 0
        self.incoming = {}
        self.injector = None
        self.cap = None

    # ---------------------------------------------------------------- main
    def run(self):
        try:
            self.sock.settimeout(40)
            rec = self.svc.password_record()
            salt = bytes.fromhex(rec["salt"]) if rec else os.urandom(16)
            self.chan = host_handshake(self.sock, bool(rec), salt)
            mtype, payload = self.chan.recv()
            auth = json.loads(payload)
            self.viewer_name = str(auth.get("name", "?"))[:40]
            self.viewer_id = str(auth.get("id", ""))[:12]
            self.caps = set(auth.get("caps", []))
            ok = check_proof(rec, self.chan.transcript, auth.get("proof"))
            if not ok:
                if auth.get("proof"):
                    time.sleep(1.0)               # slow down password guessing
                    self.chan.send_json({"t": "auth_fail", "reason": "password"})
                    return
                if not self.svc.allow_requests():
                    self.chan.send_json({"t": "auth_fail", "reason": "disabled"})
                    return
                self.chan.send_json({"t": "waiting"})
                if not self.svc.ask_user(self):
                    self.chan.send_json({"t": "auth_fail", "reason": "denied"})
                    return
            self._start_media()
        except Exception as ex:
            log.info("session setup ended: %s", ex)
            self.close()
            return
        self.svc._session_started(self)
        try:
            self.sock.settimeout(30)
            self._recv_loop()
        except Exception as ex:
            if self.alive:
                log.info("session %s ended: %s", self.viewer_name, ex)
        finally:
            self.close()

    def _start_media(self):
        from .rd_media import CaptureError, ScreenCapture
        try:
            self.cap = ScreenCapture()
        except CaptureError as ex:
            self.chan.send_json({"t": "auth_fail", "reason": str(ex)})
            raise
        self.offset = (0, 0)
        try:
            if IS_WIN:
                from .inject_win import WinInjector
                from .winapi import virtual_screen
                self.injector = WinInjector()
                vx, vy, _, _ = virtual_screen()
                self.offset = (self.cap.left - vx, self.cap.top - vy)
            else:
                from .inject_linux import UInputInjector
                self.injector = UInputInjector(self.cap.width, self.cap.height,
                                               prefix="Jisr remote")
        except Exception as ex:          # no permission to inject: still share the screen
            log.warning("input injection unavailable: %s", ex)
            self.injector = None
        self.chan.send_json({"t": "auth_ok", "w": self.cap.width, "h": self.cap.height,
                             "name": self.svc.name, "os": self.svc.os_name,
                             "id": self.svc.device_id, "view_only": self.injector is None})
        _thread(self._video_loop)

    # ---------------------------------------------------------------- video
    def _video_loop(self):
        from .rd_media import Encoder
        enc = Encoder(self.cap.width, self.cap.height, self.quality)
        self.chan.send_json({"t": "vsize", "w": enc.w, "h": enc.h})
        acks = "ack" in self.caps
        last_sent = 0.0
        last_change = 0.0
        refine_left = 0                    # extra encodes of a still picture (sharpening)
        next_t = time.monotonic()
        try:
            while self.alive:
                if enc.quality != self.quality:
                    enc.set_quality(self.quality)
                    self.chan.send_json({"t": "vsize", "w": enc.w, "h": enc.h})
                    self.keyframe.set()
                # never more than MAX_IN_FLIGHT frames on the way: bounded latency
                if acks and self.seq - self.acked >= MAX_IN_FLIGHT:
                    self.wake.clear()
                    if not self.wake.wait(0.5) and self.seq - self.acked >= MAX_IN_FLIGHT:
                        self.acked = self.seq          # lost ack: don't stall forever
                    continue
                now = time.monotonic()
                if now < next_t:
                    self.wake.clear()
                    self.wake.wait(next_t - now)
                next_t = max(next_t + 1.0 / enc.fps, time.monotonic() - 1.0 / enc.fps)
                force = self.keyframe.is_set()
                frame = self.cap.grab(force=force)
                now = time.monotonic()
                if frame is not None:
                    last_change = now
                    refine_left = 8
                elif refine_left and now - last_change > 0.15:
                    frame = self.cap.grab(force=True)      # same picture again: encoder sharpens it
                    refine_left -= 1
                    time.sleep(0.02)
                elif now - last_sent > 1.0:
                    frame = self.cap.grab(force=True)      # keep-alive refresh
                else:
                    continue
                if frame is None:
                    continue
                if force:
                    self.keyframe.clear()
                    enc.force_key = True
                for key, data in enc.encode(frame):
                    if acks:
                        self.seq += 1
                        self.chan.send(M_VIDEO2, bytes([1 if key else 0]) +
                                       self.seq.to_bytes(4, "big") + data)
                    else:
                        self.chan.send(M_VIDEO, bytes([1 if key else 0]) + data)
                last_sent = time.monotonic()
        except Exception as ex:
            if self.alive:
                log.info("video loop ended: %s", ex)
            self.close()
        finally:
            enc.close()

    # ---------------------------------------------------------------- input / control
    def _recv_loop(self):
        size = PKT.size
        ox, oy = self.offset
        while self.alive:
            mtype, payload = self.chan.recv()
            if mtype == M_ACK:
                self.acked = max(self.acked, int.from_bytes(payload[:4], "big"))
                self.wake.set()
            elif mtype == M_INPUT and self.injector is not None:
                self.wake.set()
                for off in range(0, len(payload) - len(payload) % size, size):
                    t, a, b = PKT.unpack_from(payload, off)
                    if t == T_MOVE:
                        a, b = a + ox, b + oy
                    self.injector.handle(t, a, b)
            elif mtype == M_JSON:
                self._on_json(json.loads(payload))
            elif mtype == M_FILE:
                tid, data = unpack_chunk(payload)
                inc = self.incoming.get(tid)
                if inc:
                    inc.write(data)

    def _on_json(self, m):
        t = m.get("t")
        if t == "keyframe":
            self.keyframe.set()
        elif t == "quality":
            self.quality = m.get("q", "balanced")
        elif t == "text":
            self._type_text(str(m.get("s", ""))[:2000])
        elif t == "ping":
            self.chan.send_json({"t": "pong", "ts": m.get("ts")})
        elif t == "put_begin":
            self.incoming[m["tid"]] = Incoming(downloads_dir(), m["name"], int(m.get("size", 0)))
        elif t == "put_end":
            inc = self.incoming.pop(m["tid"], None)
            if inc:
                path = inc.finish()
                self.chan.send_json({"t": "put_done", "tid": m["tid"], "path": path})
                self.svc.events("file_received", (self.viewer_name, path))
        elif t == "put_abort":
            inc = self.incoming.pop(m["tid"], None)
            if inc:
                inc.abort()
        elif t == "ls":
            self.chan.send_json(list_dir(m.get("path")))
        elif t == "get":
            _thread(self._send_file, m["tid"], m["path"])

    def _type_text(self, text):
        """Types text from phones/clipboard. Windows: any language; Linux: US-layout characters."""
        if self.injector is None:
            return
        if IS_WIN:
            from .inject_win import type_unicode
            type_unicode(text)
            return
        from .keymap import char_to_keys
        for ch in text:
            keys = char_to_keys(ch)
            if not keys:
                continue
            code, shift = keys
            if shift:
                self.injector.key(42, True)
            self.injector.key(code, True)
            self.injector.key(code, False)
            if shift:
                self.injector.key(42, False)

    def _send_file(self, tid, path):
        try:
            size = os.path.getsize(path)
            self.chan.send_json({"t": "get_begin", "tid": tid, "name": os.path.basename(path),
                                 "size": size})
            with open(path, "rb") as f:
                while self.alive:
                    data = f.read(CHUNK)
                    if not data:
                        break
                    self.chan.send(M_FILE, pack_chunk(tid, data))
            self.chan.send_json({"t": "get_end", "tid": tid})
        except OSError as ex:
            try:
                self.chan.send_json({"t": "get_error", "tid": tid, "error": str(ex)})
            except OSError:
                pass

    def close(self):
        if not self.alive:
            return
        self.alive = False
        for inc in self.incoming.values():
            inc.abort()
        if self.chan:
            self.chan.close()
        else:
            try:
                self.sock.close()
            except OSError:
                pass
        if self.injector:
            try:
                self.injector.release_all()
                if not IS_WIN:
                    self.injector.close()
            except Exception:
                pass
        if self.cap:
            self.cap.close()
        self.svc._session_ended(self)


# ====================================================================== service
class RemoteHostService:
    """Listens on the LAN, registers with the relay server and runs sessions.

    events(kind, payload): 'status' (state str), 'sessions' (list), 'file_received'
    ask(session) -> bool   (called from a worker thread; must block until answered)
    """

    def __init__(self, cfg, name, os_name, events, ask):
        self.cfg = cfg
        self.name, self.os_name = name, os_name
        self.events = events
        self._ask = ask
        self.running = False
        self.sessions = []
        self.lock = threading.Lock()
        self.lan_sock = None
        self.relay_sock = None
        self.state = "off"
        self.expected = {}                 # public ip -> time (announced by the server)
        self.upnp = UPnP()
        self.upnp_map = None
        self.lan_ok = False
        if not cfg.get("rd_id"):
            self._new_identity()

    def _new_identity(self):
        self.cfg["rd_id"] = str(secrets.randbelow(900_000_000) + 100_000_000)
        self.cfg["rd_token"] = secrets.token_hex(24)
        self.cfg.save()

    @property
    def device_id(self):
        return self.cfg["rd_id"]

    def password_record(self):
        return self.cfg.get("rd_password")

    def allow_requests(self):
        return self.cfg.get("rd_allow_requests", True)

    def ask_user(self, session):
        return self._ask(session)

    # ---------------------------------------------------------------- life
    def start(self):
        if self.running:
            return
        self.running = True
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", RD_PORT))
            s.listen(8)
            self.lan_sock = s
            self.lan_ok = True
            _thread(self._lan_loop)
            _thread(self._upnp_loop)
        except OSError as ex:
            log.warning("LAN listener: %s", ex)
        _thread(self._relay_loop)
        _thread(self._beacon_loop)

    def stop(self):
        self.running = False
        self.lan_ok = False
        _thread(self.upnp.unmap)
        for s in (self.lan_sock, self.relay_sock):
            try:
                s and s.close()
            except OSError:
                pass
        for sess in list(self.sessions):
            sess.close()
        self._set_state("off")

    def disconnect_all(self):
        for sess in list(self.sessions):
            sess.close()

    def _set_state(self, st):
        if st != self.state:
            self.state = st
            self.events("status", st)

    # ---------------------------------------------------------------- sessions
    def _spawn(self, sock, origin):
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
        except OSError:
            pass
        sess = HostSession(self, sock, origin)
        _thread(sess.run)

    def _session_started(self, sess):
        with self.lock:
            self.sessions.append(sess)
        self.events("sessions", list(self.sessions))

    def _session_ended(self, sess):
        with self.lock:
            if sess in self.sessions:
                self.sessions.remove(sess)
        self.events("sessions", list(self.sessions))

    def _lan_loop(self):
        while self.running:
            try:
                c, addr = self.lan_sock.accept()
            except OSError:
                break
            ip = addr[0]
            if not is_private(ip) and time.monotonic() - self.expected.get(ip, -1e9) > 60:
                c.close()            # internet connections only when announced by our server
                continue
            self._spawn(c, ip)

    # ---------------------------------------------------------------- relay
    def _relay_loop(self):
        while self.running:
            server = parse_server(self.cfg.get("rd_server"))
            if not server:
                self._set_state("lan")
                time.sleep(3)
                continue
            try:
                s = socket.create_connection(server, timeout=10)
                self.relay_sock = s
                reader = LineReader(s)
                self._send_line(s, {"t": "register", "id": self.device_id,
                                    "token": self.cfg["rd_token"], "name": self.name,
                                    **self._direct_info()})
                reply = json.loads(reader.readline(15) or b"{}")
                if reply.get("e") == "id_taken":
                    self._new_identity()
                    self.events("status", "new_id")
                    continue
                if reply.get("t") != "registered":
                    raise ConnectionError("registration failed")
                self._set_state("online")
                last_ping = time.monotonic()
                while self.running:
                    if time.monotonic() - last_ping > 25:
                        self._send_line(s, {"t": "ping"})
                        last_ping = time.monotonic()
                    line = reader.readline(5)
                    if line is None:
                        continue
                    if not line:
                        raise ConnectionError("server closed")
                    msg = json.loads(line)
                    if msg.get("t") == "expect":
                        self.expected[str(msg.get("ip"))] = time.monotonic()
                    elif msg.get("t") == "incoming":
                        _thread(self._accept_relay, server, msg["sid"], msg.get("from", "?"))
            except (OSError, ValueError, ConnectionError) as ex:
                if self.running:
                    log.info("relay: %s", ex)
                    self._set_state("lan")
                    time.sleep(5)
            finally:
                try:
                    self.relay_sock and self.relay_sock.close()
                except OSError:
                    pass

    def _direct_info(self):
        return {"lan": local_ipv4(), "port": RD_PORT if self.lan_ok else 0,
                "upnp": list(self.upnp_map) if self.upnp_map else None}

    def _upnp_loop(self):
        """Ask the router to forward our port so internet viewers can connect directly."""
        while self.running:
            if parse_server(self.cfg.get("rd_server")):
                try:
                    mapped = self.upnp.map_port(RD_PORT)
                except Exception as ex:
                    log.debug("upnp: %s", ex)
                    mapped = None
                if mapped != self.upnp_map:
                    self.upnp_map = mapped
                    try:
                        if self.relay_sock:
                            self._send_line(self.relay_sock, {"t": "update", **self._direct_info()})
                    except OSError:
                        pass
            for _ in range(20 * 60):          # renew every 20 minutes
                if not self.running:
                    return
                time.sleep(1)

    @staticmethod
    def _send_line(sock, obj):
        sock.sendall((json.dumps(obj) + "\n").encode())

    def _accept_relay(self, server, sid, origin):
        try:
            s = socket.create_connection(server, timeout=10)
            s.sendall((json.dumps({"t": "accept", "sid": sid}) + "\n").encode())
            s.settimeout(None)
            self._spawn(s, origin)
        except OSError as ex:
            log.info("accept relay: %s", ex)

    # ---------------------------------------------------------------- LAN beacon
    def _beacon_loop(self):
        from .net import _directed_broadcast
        from .protocol import UDP_PORT
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while self.running:
            msg = json.dumps({"app": "jisr-rd", "id": self.device_id, "name": self.name,
                              "port": RD_PORT, "os": self.os_name}).encode()
            for target in ("255.255.255.255", _directed_broadcast()):
                if target:
                    try:
                        s.sendto(msg, (target, UDP_PORT))
                    except OSError:
                        pass
            time.sleep(2)
        s.close()
