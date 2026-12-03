#!/usr/bin/env python3
"""Jisr ID & relay server.

Gives every computer a permanent ID and connects viewers to computers that
are behind routers/NAT. Traffic is end-to-end encrypted between the two
computers; this server only forwards bytes and cannot read them.

    python3 jisr_relay.py --port 21116 --data /var/lib/jisr

No third-party packages needed (Python 3.8+).
"""
import argparse
import asyncio
import json
import logging
import os
import secrets
import time

log = logging.getLogger("jisr-relay")


class Relay:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.ids_path = os.path.join(data_dir, "ids.json")
        try:
            with open(self.ids_path) as f:
                self.ids = json.load(f)          # id -> token hash
        except (OSError, ValueError):
            self.ids = {}
        self.online = {}                         # id -> (writer, name)
        self.direct = {}                         # id -> {"public": ip, "lan": [...], "port", "upnp"}
        self.pending = {}                        # sid -> future(reader, writer)
        self.attempts = {}                       # ip -> [timestamps]
        self.stats = {"sessions": 0, "bytes": 0}

    def _save(self):
        tmp = self.ids_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.ids, f)
        os.replace(tmp, self.ids_path)

    @staticmethod
    def _hash(token):
        import hashlib
        return hashlib.sha256(token.encode()).hexdigest()

    def _limited(self, ip, limit=60, window=60):
        now = time.time()
        lst = [t for t in self.attempts.get(ip, []) if now - t < window]
        lst.append(now)
        self.attempts[ip] = lst
        return len(lst) > limit

    async def handle(self, reader, writer):
        ip = writer.get_extra_info("peername", ("?",))[0]
        try:
            line = await asyncio.wait_for(reader.readline(), 15)
            msg = json.loads(line or b"{}")
        except (asyncio.TimeoutError, ValueError, ConnectionError):
            writer.close()
            return
        if self._limited(ip):
            writer.close()
            return
        t = msg.get("t")
        try:
            if t == "register":
                await self.on_register(msg, reader, writer, ip)
            elif t == "lookup":
                await self.on_lookup(msg, writer, ip)
            elif t == "connect":
                await self.on_connect(msg, reader, writer, ip)
            elif t == "accept":
                await self.on_accept(msg, reader, writer)
            else:
                writer.close()
        except (ConnectionError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            if not writer.is_closing():
                writer.close()

    @staticmethod
    async def send(writer, obj):
        writer.write((json.dumps(obj) + "\n").encode())
        await writer.drain()

    # ---------------------------------------------------- computers register
    async def on_register(self, msg, reader, writer, ip="?"):
        did, token = str(msg.get("id", "")), str(msg.get("token", ""))
        if not (did.isdigit() and len(did) == 9 and len(token) >= 16):
            await self.send(writer, {"t": "error", "e": "bad_request"})
            return
        known = self.ids.get(did)
        if known is None:
            self.ids[did] = self._hash(token)
            self._save()
        elif known != self._hash(token):
            await self.send(writer, {"t": "error", "e": "id_taken"})
            return
        old = self.online.get(did)
        if old:
            old[0].close()
        self.online[did] = (writer, str(msg.get("name", ""))[:40])
        lan = [str(x) for x in msg.get("lan", [])][:8]
        upnp = msg.get("upnp")
        self.direct[did] = {"public": ip, "lan": lan, "port": int(msg.get("port", 0) or 0),
                            "upnp": [str(upnp[0]), int(upnp[1])] if upnp else None}
        await self.send(writer, {"t": "registered", "id": did})
        log.info("online %s", did)
        try:
            while True:
                line = await asyncio.wait_for(reader.readline(), 90)
                if not line:
                    break
                m = json.loads(line)
                if m.get("t") == "ping":
                    await self.send(writer, {"t": "pong"})
                elif m.get("t") == "update":        # new UPnP mapping / addresses
                    d = self.direct.get(did)
                    if d is not None:
                        upnp = m.get("upnp")
                        d["upnp"] = [str(upnp[0]), int(upnp[1])] if upnp else None
                        d["lan"] = [str(x) for x in m.get("lan", d["lan"])][:8]
        except (asyncio.TimeoutError, ValueError):
            pass
        finally:
            if self.online.get(did, (None,))[0] is writer:
                del self.online[did]
                self.direct.pop(did, None)
                log.info("offline %s", did)

    # ---------------------------------------------------- direct (P2P) lookup
    async def on_lookup(self, msg, writer, ip):
        did = str(msg.get("id", ""))
        host = self.online.get(did)
        d = self.direct.get(did)
        if not host or not d:
            await self.send(writer, {"t": "offline"})
            return
        cands = []
        if d["port"]:
            if ip == d["public"]:                       # same network behind the same router
                cands += [[a, d["port"]] for a in d["lan"]]
            if d["public"] in d["lan"]:                 # the computer has a public address itself
                cands.append([d["public"], d["port"]])
        if d["upnp"] and ip != d["public"]:
            cands.append(d["upnp"])
        if cands:
            try:
                await self.send(host[0], {"t": "expect", "ip": ip})
            except (ConnectionError, OSError):
                pass
        await self.send(writer, {"t": "candidates", "list": cands})

    # ---------------------------------------------------- viewer connects
    async def on_connect(self, msg, reader, writer, ip):
        did = str(msg.get("id", ""))
        host = self.online.get(did)
        if not host:
            await self.send(writer, {"t": "offline"})
            return
        sid = secrets.token_hex(12)
        fut = asyncio.get_running_loop().create_future()
        self.pending[sid] = fut
        try:
            await self.send(host[0], {"t": "incoming", "sid": sid, "from": ip})
            hreader, hwriter = await asyncio.wait_for(fut, 15)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            await self.send(writer, {"t": "offline"})
            return
        finally:
            self.pending.pop(sid, None)
        await self.send(writer, {"t": "ok"})
        self.stats["sessions"] += 1
        log.info("session %s -> %s", ip, did)
        await self.pipe(reader, writer, hreader, hwriter)

    async def on_accept(self, msg, reader, writer):
        fut = self.pending.get(str(msg.get("sid", "")))
        if fut is None or fut.done():
            return
        done = asyncio.get_running_loop().create_future()
        fut.set_result((reader, writer))
        writer._jisr_done = done        # keep the host side open until the pipe ends
        await done

    async def pipe(self, r1, w1, r2, w2):
        async def copy(src, dst):
            try:
                while True:
                    data = await src.read(262144)
                    if not data:
                        break
                    self.stats["bytes"] += len(data)
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, OSError):
                pass
            finally:
                for w in (w1, w2):
                    if not w.is_closing():
                        w.close()
        try:
            await asyncio.gather(copy(r1, w2), copy(r2, w1))
        finally:
            done = getattr(w2, "_jisr_done", None)
            if done and not done.done():
                done.set_result(True)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=21116)
    ap.add_argument("--data", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    relay = Relay(args.data)
    server = await asyncio.start_server(relay.handle, "0.0.0.0", args.port, limit=1 << 20)
    log.info("Jisr relay listening on %s", args.port)

    async def report():
        while True:
            await asyncio.sleep(600)
            log.info("online=%d sessions=%d relayed=%.1f MB", len(relay.online),
                     relay.stats["sessions"], relay.stats["bytes"] / 1e6)
    asyncio.get_running_loop().create_task(report())
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
