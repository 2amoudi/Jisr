"""Networking: host server, guest client and LAN discovery."""
import json
import logging
import queue
import socket
import threading
import time

from .protocol import (PKT, T_PING, TCP_PORT, UDP_PORT, AuthError, HandshakeError,
                       VersionError, guest_handshake, host_handshake)

log = logging.getLogger("jisr.net")
SIDES = ("right", "left", "top", "bottom")


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _thread(fn, *args):
    t = threading.Thread(target=fn, args=args, daemon=True)
    t.start()
    return t


# ====================================================================== host
class GuestConn:
    """One connected extra computer, as seen by the main computer."""

    def __init__(self, server, chan, addr, hello):
        self.server = server
        self.chan = chan
        self.addr = addr[0]
        self.name = str(hello.get("name", addr[0]))[:40]
        self.side = hello["side"]
        self.w = max(int(hello.get("w", 1920)), 2)
        self.h = max(int(hello.get("h", 1080)), 2)
        self.os = str(hello.get("os", ""))[:20]
        self.q = queue.Queue()
        self.alive = True
        _thread(self._sender)
        _thread(self._receiver)

    def send(self, t, a=0, b=0):
        if self.alive:
            self.q.put(PKT.pack(t, a, b))

    def _sender(self):
        try:
            while self.alive:
                try:
                    first = self.q.get(timeout=1.0)
                except queue.Empty:
                    first = PKT.pack(T_PING, 0, 0)
                batch = [first]
                while len(batch) < 400:
                    try:
                        batch.append(self.q.get_nowait())
                    except queue.Empty:
                        break
                self.chan.send(b"".join(batch))
        except Exception as ex:
            log.info("send to %s failed: %s", self.name, ex)
        self.close()

    def _receiver(self):
        try:
            while self.alive:
                msg = json.loads(self.chan.recv())
                if msg.get("t") == "size":
                    self.w = max(int(msg["w"]), 2)
                    self.h = max(int(msg["h"]), 2)
        except Exception as ex:
            if self.alive:
                log.info("guest %s gone: %s", self.name, ex)
        self.close()

    def close(self):
        if not self.alive:
            return
        self.alive = False
        self.chan.close()
        self.server._guest_closed(self)


class HostServer:
    def __init__(self, controller, name, code_getter, os_name=""):
        self.ctrl = controller
        self.name = name
        self.code_getter = code_getter
        self.os_name = os_name
        self.running = False
        self.sock = None
        self.fails = {}                 # ip -> [timestamps]
        self.conns = set()

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", TCP_PORT))   # raises OSError if busy
        s.listen(8)
        self.sock = s
        self.running = True
        _thread(self._accept_loop)
        _thread(self._beacon_loop)
        log.info("host listening on %s", TCP_PORT)

    def stop(self):
        self.running = False
        try:
            self.sock.close()
        except (OSError, AttributeError):
            pass
        for g in list(self.conns):
            g.close()

    def _guest_closed(self, g):
        self.conns.discard(g)
        self.ctrl.remove_guest(g)

    def _accept_loop(self):
        while self.running:
            try:
                c, addr = self.sock.accept()
            except OSError:
                break
            _thread(self._handshake, c, addr)

    def _blocked(self, ip):
        now = time.time()
        recent = [t for t in self.fails.get(ip, []) if now - t < 600]
        self.fails[ip] = recent
        return len(recent) >= 15

    def _handshake(self, c, addr):
        ip = addr[0]
        if self._blocked(ip):
            c.close()
            return
        try:
            c.settimeout(6)
            chan = host_handshake(c, self.code_getter())
            hello = json.loads(chan.recv())
            if hello.get("side") not in SIDES:
                raise HandshakeError("bad side")
            chan.send(json.dumps({"name": self.name, "os": self.os_name}).encode())
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            c.settimeout(8)
        except AuthError:
            self.fails.setdefault(ip, []).append(time.time())
            log.warning("wrong pairing code from %s", ip)
            time.sleep(1.0)
            c.close()
            return
        except Exception as ex:
            log.info("handshake with %s failed: %s", ip, ex)
            c.close()
            return
        if not self.running:
            c.close()
            return
        g = GuestConn(self, chan, addr, hello)
        self.conns.add(g)
        log.info("guest %s (%s) connected on the %s, %dx%d", g.name, ip, g.side, g.w, g.h)
        self.ctrl.add_guest(g)

    def _beacon_loop(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        msg = json.dumps({"app": "jisr", "v": 1, "name": self.name,
                          "port": TCP_PORT, "os": self.os_name}).encode()
        while self.running:
            for target in ("255.255.255.255", _directed_broadcast()):
                if target:
                    try:
                        s.sendto(msg, (target, UDP_PORT))
                    except OSError:
                        pass
            time.sleep(2)
        s.close()


def _directed_broadcast():
    ip = local_ip()
    parts = ip.split(".")
    if len(parts) == 4 and ip != "127.0.0.1":
        return ".".join(parts[:3] + ["255"])
    return None


# ===================================================================== guest
class GuestClient:
    """Connects to a main computer and injects whatever it receives.

    on_status(state, info): 'connecting' | 'connected'(host name) |
    'retrying'(error) | 'wrong_code' | 'version' | 'stopped'
    """

    def __init__(self, host, code, side, name, injector, os_name, on_status, port=TCP_PORT):
        self.host, self.port, self.code = host, port, code
        self.side, self.name, self.os_name = side, name, os_name
        self.inj = injector
        self.on_status = on_status
        self.running = False
        self.chan = None

    def start(self):
        self.running = True
        _thread(self._run)

    def stop(self):
        self.running = False
        if self.chan:
            self.chan.close()

    def _run(self):
        while self.running:
            self.on_status("connecting", self.host)
            try:
                self._session()
            except AuthError:
                self.running = False
                self.on_status("wrong_code", None)
                break
            except VersionError:
                self.running = False
                self.on_status("version", None)
                break
            except Exception as ex:
                if self.running:
                    log.info("guest session ended: %s", ex)
                    self.on_status("retrying", str(ex))
            finally:
                self.inj.release_all()
                self.chan = None
            for _ in range(20):
                if not self.running:
                    break
                time.sleep(0.1)
        self.on_status("stopped", None)

    def _session(self):
        s = socket.create_connection((self.host, self.port), timeout=5)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        chan = guest_handshake(s, self.code)
        self.chan = chan
        w, h = self.inj.size()
        chan.send(json.dumps({"name": self.name, "side": self.side, "w": w, "h": h,
                              "os": self.os_name}).encode())
        info = json.loads(chan.recv())
        s.settimeout(6)
        self.on_status("connected", info.get("name", self.host))
        _thread(self._keepalive, chan)
        size = PKT.size
        handle = self.inj.handle
        while self.running:
            data = chan.recv()
            for off in range(0, len(data) - len(data) % size, size):
                handle(*PKT.unpack_from(data, off))

    def _keepalive(self, chan):
        last = None
        while self.running and self.chan is chan:
            try:
                w, h = self.inj.size()
                if (w, h) != last and last is not None:
                    chan.send(json.dumps({"t": "size", "w": w, "h": h}).encode())
                else:
                    chan.send(b'{"t":"ping"}')
                last = (w, h)
            except Exception:
                break
            time.sleep(2)


# ================================================================= discovery
class Discovery:
    """Listens for main computers announcing themselves on the LAN."""

    def __init__(self):
        self.hosts = {}
        self.rd_hosts = {}        # remote-desktop computers on the LAN: id -> info
        self.running = False
        self.sock = None

    def start(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", UDP_PORT))
        except OSError as ex:
            log.warning("discovery unavailable: %s", ex)
            return
        self.sock = s
        self.running = True
        _thread(self._loop)

    def stop(self):
        self.running = False
        if self.sock:
            self.sock.close()

    def _loop(self):
        own = local_ip()
        while self.running:
            try:
                data, addr = self.sock.recvfrom(2048)
                msg = json.loads(data)
            except OSError:
                break
            except ValueError:
                continue
            if addr[0] == own:
                continue
            if msg.get("app") == "jisr-rd":
                self.rd_hosts[str(msg.get("id"))] = {
                    "ip": addr[0], "id": str(msg.get("id")), "port": int(msg.get("port", 24852)),
                    "name": str(msg.get("name", addr[0]))[:40], "os": str(msg.get("os", ""))[:20],
                    "seen": time.time()}
                continue
            if msg.get("app") != "jisr":
                continue
            self.hosts[addr[0]] = {"ip": addr[0], "name": str(msg.get("name", addr[0]))[:40],
                                   "os": str(msg.get("os", ""))[:20], "seen": time.time()}

    def rd_current(self):
        now = time.time()
        return sorted((h for h in self.rd_hosts.values() if now - h["seen"] < 7),
                      key=lambda h: h["name"].lower())

    def rd_lookup(self, device_id):
        h = self.rd_hosts.get(device_id)
        return h if h and time.time() - h["seen"] < 7 else None

    def current(self):
        now = time.time()
        return sorted((h for h in self.hosts.values() if now - h["seen"] < 7),
                      key=lambda h: h["name"].lower())
