"""Remote-desktop viewer: connection, decoding, session window and file transfer."""
import json
import logging
import os
import queue
import socket
import sys
import threading
import time

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QDesktopServices, QImage, QKeySequence, QPainter
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QToolBar, QVBoxLayout,
                               QWidget)

from .protocol import (BTN_EXTRA, BTN_LEFT, BTN_MIDDLE, BTN_RIGHT, BTN_SIDE, PKT, T_BUTTON,
                       T_KEY, T_MOVE, T_RELEASE_ALL, T_WHEEL)
from .rd_files import CHUNK, Incoming, downloads_dir, pack_chunk, unpack_chunk
from .rd_host import LineReader, parse_server
from .rd_proto import (M_ACK, M_FILE, M_INPUT, M_JSON, M_VIDEO, M_VIDEO2, RD_PORT, password_key,
                       proof, viewer_handshake)

log = logging.getLogger("jisr.rd.viewer")
IS_WIN = sys.platform == "win32"


class ConnectFailed(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _thread(fn, *a):
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    return t


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


# ====================================================================== network session
class ViewerSession(QObject):
    status = Signal(str, object)      # connecting | waiting | connected(info) | failed(reason) | closed
    frame_ready = Signal()
    message = Signal(dict)            # file-protocol / transfer progress
    stats = Signal(dict)

    def __init__(self, target, password, cfg, discovery, my_name):
        super().__init__()
        self.target = target.strip().replace(" ", "")
        self.password = password
        self.cfg = cfg
        self.discovery = discovery
        self.my_name = my_name
        self.chan = None
        self.alive = True
        self.route = ""
        self.info = {}
        self.inq = queue.Queue()
        self.latest = None
        self.lock = threading.Lock()
        self.downloads = {}
        self.next_tid = 1
        self.rtt = 0
        self.frames = 0
        self.rx_bytes = 0

    # ---------------------------------------------------------------- connect
    def start(self):
        _thread(self._run)

    def _open(self):
        t = self.target
        if t.isdigit() and len(t) == 9:
            lan = self.discovery.rd_lookup(t) if self.discovery else None
            if lan:
                try:
                    s = socket.create_connection((lan["ip"], lan["port"]), timeout=3)
                    self.route = "lan"
                    return s
                except OSError:
                    pass
            server = parse_server(self.cfg.get("rd_server"))
            if not server:
                raise ConnectFailed("no_server")
            direct = self._try_direct(server, t)
            if direct:
                self.route = "p2p"
                self.expect_id = t
                return direct
            try:
                s = socket.create_connection(server, timeout=10)
            except OSError:
                raise ConnectFailed("server_unreachable")
            s.sendall((json.dumps({"t": "connect", "id": t}) + "\n").encode())
            reply = LineReader(s).readline(25)
            msg = json.loads(reply or b"{}")
            if msg.get("t") != "ok":
                s.close()
                raise ConnectFailed("offline")
            self.route = "relay"
            return s
        host, port = t, RD_PORT
        if t.count(":") == 1:
            host, p = t.split(":")
            port = int(p)
        try:
            s = socket.create_connection((host, port), timeout=6)
        except OSError:
            raise ConnectFailed("offline")
        self.route = "lan"
        return s

    def _try_direct(self, server, target):
        """Ask the server for the computer's direct addresses and race them (2 s)."""
        from .p2p import connect_first
        try:
            s = socket.create_connection(server, timeout=8)
        except OSError:
            raise ConnectFailed("server_unreachable")
        try:
            s.sendall((json.dumps({"t": "lookup", "id": target}) + "\n").encode())
            msg = json.loads(LineReader(s).readline(8) or b"{}")
        except (OSError, ValueError):
            return None                     # older server without direct support
        finally:
            s.close()
        if msg.get("t") == "offline":
            raise ConnectFailed("offline")
        cands = [tuple(c) for c in msg.get("list", []) if isinstance(c, list) and len(c) == 2]
        sock = connect_first(cands, timeout=2.0)
        if sock:
            log.info("direct connection to %s", sock.getpeername())
        return sock

    def _run(self):
        try:
            self.status.emit("connecting", None)
            sock = self._open()
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
            sock.settimeout(45)
            chan, salt, has_pw = viewer_handshake(sock)
            self.chan = chan
            saved = self.cfg.get("rd_saved", {}).get(self.target)
            key = None
            if self.password:
                key = password_key(self.password, salt)
            elif has_pw and saved and saved.get("salt") == salt.hex():
                key = bytes.fromhex(saved["key"])
            chan.send_json({"t": "auth", "name": self.my_name, "id": self.cfg.get("rd_id", ""),
                            "proof": proof(key, chan.transcript) if key else None,
                            "caps": ["ack", "text"]})
            while True:
                mtype, payload = chan.recv()
                m = json.loads(payload)
                if m.get("t") == "waiting":
                    self.status.emit("waiting", None)
                elif m.get("t") == "auth_fail":
                    raise ConnectFailed(m.get("reason", "denied"))
                elif m.get("t") == "auth_ok":
                    if getattr(self, "expect_id", None) and m.get("id") != self.expect_id:
                        raise ConnectFailed("network")
                    self.info = m
                    break
            if key and self.password and self.cfg.get("rd_remember", True):
                saved_all = dict(self.cfg.get("rd_saved", {}))
                saved_all[self.target] = {"salt": salt.hex(), "key": key.hex()}
                self.cfg["rd_saved"] = saved_all
                self.cfg.save()
            sock.settimeout(30)
            self.status.emit("connected", dict(self.info, route=self.route))
            _thread(self._sender)
            _thread(self._pinger)
            self._recv_loop()
        except ConnectFailed as ex:
            self.status.emit("failed", ex.reason)
        except Exception as ex:
            if self.alive:
                log.info("session ended: %s", ex)
                self.status.emit("failed" if not self.info else "closed", "network")
        finally:
            self.close()

    # ---------------------------------------------------------------- receive
    def _recv_loop(self):
        from .rd_media import Decoder
        dec = Decoder()
        self.chan.send_json({"t": "keyframe"})
        while self.alive:
            mtype, payload = self.chan.recv()
            self.rx_bytes += len(payload) + 20
            if mtype in (M_VIDEO, M_VIDEO2):
                data = payload[1:] if mtype == M_VIDEO else payload[5:]
                try:
                    res = dec.decode(data)
                except Exception:
                    self.chan.send_json({"t": "keyframe"})
                    res = None
                if mtype == M_VIDEO2:
                    self.chan.send(M_ACK, payload[1:5])     # lets the host bound the latency
                if res is None:
                    continue
                buf, w, h = res
                img = QImage(buf, w, h, w * 4, QImage.Format_RGB32).copy()
                with self.lock:
                    pending = self.latest is not None
                    self.latest = img
                self.frames += 1
                if not pending:
                    self.frame_ready.emit()
            elif mtype == M_JSON:
                self._on_json(json.loads(payload))
            elif mtype == M_FILE:
                tid, data = unpack_chunk(payload)
                d = self.downloads.get(tid)
                if d:
                    d.write(data)
                    if d.size:
                        self.message.emit({"t": "progress", "dir": "down", "name": d.name,
                                           "pct": int(d.done * 100 / d.size)})

    def take_frame(self):
        with self.lock:
            img, self.latest = self.latest, None
        return img

    def _on_json(self, m):
        t = m.get("t")
        if t == "pong":
            self.rtt = int((time.monotonic() - float(m.get("ts", 0))) * 1000)
        elif t == "get_begin":
            inc = Incoming(downloads_dir(), m["name"], int(m.get("size", 0)))
            inc.name = m["name"]
            self.downloads[m["tid"]] = inc
        elif t == "get_end":
            inc = self.downloads.pop(m["tid"], None)
            if inc:
                path = inc.finish()
                self.message.emit({"t": "done", "dir": "down", "name": inc.name, "path": path})
        elif t == "get_error":
            self.downloads.pop(m["tid"], None)
            self.message.emit({"t": "error", "error": m.get("error", "")})
        else:
            self.message.emit(m)

    # ---------------------------------------------------------------- send
    def send_input(self, t, a=0, b=0):
        self.inq.put((t, int(a), int(b)))

    def send_json(self, obj):
        if self.chan and self.alive:
            try:
                self.chan.send_json(obj)
            except OSError:
                self.close()

    def _sender(self):
        try:
            while self.alive:
                try:
                    first = self.inq.get(timeout=0.5)
                except queue.Empty:
                    continue
                items = [first]
                while len(items) < 200:
                    try:
                        items.append(self.inq.get_nowait())
                    except queue.Empty:
                        break
                out, last_move = [], None
                for t, a, b in items:              # keep only the newest move in a run
                    if t == T_MOVE:
                        last_move = (a, b)
                        continue
                    if last_move:
                        out.append(PKT.pack(T_MOVE, *last_move))
                        last_move = None
                    out.append(PKT.pack(t, a, b))
                if last_move:
                    out.append(PKT.pack(T_MOVE, *last_move))
                self.chan.send(M_INPUT, b"".join(out))
        except Exception:
            self.close()

    def _pinger(self):
        last_frames, last_bytes, last_t = 0, 0, time.monotonic()
        while self.alive:
            time.sleep(1)
            self.send_json({"t": "ping", "ts": time.monotonic()})
            now = time.monotonic()
            dt = now - last_t
            self.stats.emit({"fps": round((self.frames - last_frames) / dt),
                             "kbps": int((self.rx_bytes - last_bytes) * 8 / dt / 1000),
                             "rtt": self.rtt, "route": self.route})
            last_frames, last_bytes, last_t = self.frames, self.rx_bytes, now

    # ---------------------------------------------------------------- files
    def upload(self, paths):
        _thread(self._upload, list(paths))

    def _upload(self, paths):
        for path in paths:
            if not os.path.isfile(path) or not self.alive:
                continue
            tid = self.next_tid
            self.next_tid += 1
            name = os.path.basename(path)
            size = os.path.getsize(path)
            try:
                self.chan.send_json({"t": "put_begin", "tid": tid, "name": name, "size": size})
                sent = 0
                last_pct = -1
                with open(path, "rb") as f:
                    while self.alive:
                        data = f.read(CHUNK)
                        if not data:
                            break
                        self.chan.send(M_FILE, pack_chunk(tid, data))
                        sent += len(data)
                        pct = int(sent * 100 / size) if size else 100
                        if pct != last_pct:
                            self.message.emit({"t": "progress", "dir": "up", "name": name,
                                               "pct": pct})
                            last_pct = pct
                self.chan.send_json({"t": "put_end", "tid": tid})
            except OSError:
                return

    def download(self, remote_path):
        tid = 100000 + self.next_tid
        self.next_tid += 1
        self.send_json({"t": "get", "tid": tid, "path": remote_path})

    def close(self):
        if not self.alive:
            return
        self.alive = False
        for d in self.downloads.values():
            d.abort()
        if self.chan:
            self.chan.close()
        self.status.emit("closed", None)


# ====================================================================== input mapping
def key_to_linux(ev):
    sc = ev.nativeScanCode()
    if IS_WIN:
        from .winapi import win_to_linux
        return win_to_linux(ev.nativeVirtualKey(), sc & 0xFF, bool(sc & 0x100))
    return sc - 8 if sc > 8 else 0


QT_BUTTONS = {Qt.LeftButton: BTN_LEFT, Qt.RightButton: BTN_RIGHT, Qt.MiddleButton: BTN_MIDDLE,
              Qt.BackButton: BTN_SIDE, Qt.ForwardButton: BTN_EXTRA}


class RemoteView(QWidget):
    def __init__(self, session):
        super().__init__()
        self.s = session
        self.img = None
        self.actual = False            # 1:1 pixels instead of fit-to-window
        self.remote_w = self.remote_h = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(320, 200)
        self.setCursor(Qt.ArrowCursor)

    def set_remote_size(self, w, h):
        self.remote_w, self.remote_h = w, h

    def new_frame(self):
        img = self.s.take_frame()
        if img is not None:
            if self.actual and (self.img is None or self.img.size() != img.size()):
                self.setFixedSize(img.size() / max(self.devicePixelRatioF(), 1.0))
            self.img = img
            self.update()

    def set_actual(self, on):
        self.actual = on
        if on and self.img is not None:
            self.setFixedSize(self.img.size() / max(self.devicePixelRatioF(), 1.0))
        elif not on:
            self.setMinimumSize(320, 200)
            self.setMaximumSize(16777215, 16777215)

    def _target_rect(self):
        if self.img is None or self.actual:
            return QRectF(0, 0, self.width(), self.height())
        iw, ih = self.img.width(), self.img.height()
        scale = min(self.width() / iw, self.height() / ih)
        w, h = iw * scale, ih * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b1220"))
        if self.img is not None:
            r = self._target_rect()
            p.setRenderHint(QPainter.SmoothPixmapTransform, r.width() < self.img.width())
            p.drawImage(r, self.img)

    def _map(self, pos):
        if not self.remote_w:
            return None
        r = self._target_rect()
        x = (pos.x() - r.x()) / max(r.width(), 1) * self.remote_w
        y = (pos.y() - r.y()) / max(r.height(), 1) * self.remote_h
        return (min(max(int(x), 0), self.remote_w - 1), min(max(int(y), 0), self.remote_h - 1))

    def mouseMoveEvent(self, ev):
        p = self._map(ev.position())
        if p:
            self.s.send_input(T_MOVE, *p)

    def mousePressEvent(self, ev):
        self.mouseMoveEvent(ev)
        b = QT_BUTTONS.get(ev.button())
        if b:
            self.s.send_input(T_BUTTON, b, 1)

    def mouseReleaseEvent(self, ev):
        b = QT_BUTTONS.get(ev.button())
        if b:
            self.s.send_input(T_BUTTON, b, 0)

    def mouseDoubleClickEvent(self, ev):
        self.mousePressEvent(ev)

    def wheelEvent(self, ev):
        d = ev.angleDelta()
        self.s.send_input(T_WHEEL, d.y(), -d.x())

    def keyPressEvent(self, ev):
        code = key_to_linux(ev)
        if code:
            self.s.send_input(T_KEY, code, 1)

    def keyReleaseEvent(self, ev):
        if ev.isAutoRepeat():
            return
        code = key_to_linux(ev)
        if code:
            self.s.send_input(T_KEY, code, 0)

    def focusNextPrevChild(self, _):
        return False            # keep Tab for the remote computer

    def focusOutEvent(self, ev):
        self.s.send_input(T_RELEASE_ALL)
        super().focusOutEvent(ev)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.s.upload(paths)


# ====================================================================== remote files dialog
class RemoteFilesDialog(QDialog):
    def __init__(self, parent, session, t):
        super().__init__(parent)
        self.s, self.t = session, t
        self.setWindowTitle(t("rd_remote_files"))
        self.resize(560, 480)
        lay = QVBoxLayout(self)
        nav = QHBoxLayout()
        self.up_btn = QPushButton("⬆")
        self.up_btn.setFixedWidth(40)
        self.up_btn.clicked.connect(lambda: self._ls(self.parent_path))
        self.home_btn = QPushButton(t("rd_home"))
        self.home_btn.clicked.connect(lambda: self._ls(""))
        self.drives = QComboBox()
        self.drives.activated.connect(lambda i: self._ls(self.drives.itemText(i)))
        self.drives.hide()
        self.path_lbl = QLabel()
        self.path_lbl.setLayoutDirection(Qt.LeftToRight)
        nav.addWidget(self.up_btn)
        nav.addWidget(self.home_btn)
        nav.addWidget(self.drives)
        nav.addWidget(self.path_lbl, 1)
        lay.addLayout(nav)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.list, 1)
        btns = QHBoxLayout()
        self.get_btn = QPushButton(t("rd_download_selected"))
        self.get_btn.setObjectName("primary")
        self.get_btn.clicked.connect(self._download)
        self.dest = QPushButton(t("rd_open_downloads"))
        self.dest.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(downloads_dir())))
        btns.addWidget(self.dest)
        btns.addStretch(1)
        btns.addWidget(self.get_btn)
        lay.addLayout(btns)
        self.path = ""
        self.parent_path = ""
        session.message.connect(self._on_msg)
        self._ls("")

    def _ls(self, path):
        self.s.send_json({"t": "ls", "path": path})

    def _on_msg(self, m):
        if m.get("t") != "ls_result":
            return
        self.path, self.parent_path = m["path"], m.get("parent", "")
        self.path_lbl.setText(self.path)
        if m.get("roots"):
            self.drives.clear()
            self.drives.addItems(m["roots"])
            self.drives.show()
        self.list.clear()
        if m.get("error"):
            self.list.addItem(m["error"])
        for e in m["entries"]:
            label = ("📁  " + e["name"]) if e["dir"] else f"📄  {e['name']}    ({human_size(e['size'])})"
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, e)
            self.list.addItem(it)

    def _join(self, name):
        sep = "\\" if "\\" in self.path or (len(self.path) > 1 and self.path[1] == ":") else "/"
        return self.path.rstrip("/\\") + sep + name

    def _open(self, item):
        e = item.data(Qt.UserRole)
        if e and e["dir"]:
            self._ls(self._join(e["name"]))

    def _download(self):
        for it in self.list.selectedItems():
            e = it.data(Qt.UserRole)
            if e and not e["dir"]:
                self.s.download(self._join(e["name"]))


# ====================================================================== session window
class SessionWindow(QMainWindow):
    closed = Signal(object)

    def __init__(self, session, t, title):
        super().__init__()
        self.s, self.t = session, t
        self.setWindowTitle(title)
        self.resize(1280, 780)
        self.view = RemoteView(session)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.view)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setStyleSheet("QScrollArea{background:#0b1220;border:none}")
        self.setCentralWidget(self.scroll)
        self.files_dlg = None

        tb = QToolBar()
        tb.setMovable(False)
        self.tb = tb
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.act_full = QAction(t("rd_fullscreen"), self)
        self.act_full.triggered.connect(self.toggle_full)
        tb.addAction(self.act_full)
        self.quality = QComboBox()
        for key in ("speed", "balanced", "best"):
            self.quality.addItem(t("rd_q_" + key), key)
        self.quality.setCurrentIndex(1)
        self.quality.currentIndexChanged.connect(
            lambda i: session.send_json({"t": "quality", "q": self.quality.itemData(i)}))
        tb.addWidget(self.quality)
        self.act_actual = QAction(t("rd_actual_size"), self)
        self.act_actual.setCheckable(True)
        self.act_actual.toggled.connect(self._actual)
        tb.addAction(self.act_actual)
        tb.addSeparator()
        act_paste = QAction(t("rd_paste_text"), self)
        act_paste.triggered.connect(self._paste)
        tb.addAction(act_paste)
        act_send = QAction(t("rd_send_files"), self)
        act_send.triggered.connect(self._send_files)
        tb.addAction(act_send)
        act_browse = QAction(t("rd_remote_files"), self)
        act_browse.triggered.connect(self._browse)
        tb.addAction(act_browse)
        tb.addSeparator()
        act_close = QAction(t("rd_disconnect"), self)
        act_close.triggered.connect(self.close)
        tb.addAction(act_close)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.stat = QLabel()
        self.stat.setLayoutDirection(Qt.LeftToRight)
        tb.addWidget(self.stat)

        sc = QAction(self)
        sc.setShortcut(QKeySequence("Ctrl+Alt+F"))
        sc.setShortcutContext(Qt.ApplicationShortcut)
        sc.triggered.connect(self.toggle_full)
        self.addAction(sc)

        self.statusBar().setSizeGripEnabled(False)
        session.frame_ready.connect(self.view.new_frame)
        session.stats.connect(self._stats)
        session.message.connect(self._msg)
        session.status.connect(self._status)
        if session.info:
            self.view.set_remote_size(session.info["w"], session.info["h"])
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(lambda: self.isFullScreen() and self.tb.hide())
        self.view.setFocus()
        if session.info.get("view_only"):
            QTimer.singleShot(500, lambda: self.statusBar().showMessage(t("rd_view_only")))

    def toggle_full(self):
        if self.isFullScreen():
            self.showNormal()
            self.tb.show()
            self.statusBar().show()
            self.act_full.setText(self.t("rd_fullscreen"))
        else:
            self.showFullScreen()
            self.statusBar().hide()
            self.act_full.setText(self.t("rd_window"))
            self.hide_timer.start(1500)
        self.view.setFocus()

    def _actual(self, on):
        self.scroll.setWidgetResizable(not on)
        self.view.set_actual(on)
        self.view.setFocus()

    def _paste(self):
        text = QApplication.clipboard().text()
        if text:
            self.s.send_json({"t": "text", "s": text[:2000]})
        self.view.setFocus()

    def _stats(self, st):
        route = self.t("rd_route_relay") if st["route"] == "relay" else self.t("rd_route_lan")
        self.stat.setText(f"{st['fps']} fps · {st['rtt']} ms · {st['kbps'] / 1000:.1f} Mbps · {route}  ")
        if self.isFullScreen():
            pos = self.mapFromGlobal(QCursor.pos())
            if pos.y() < 6 and not self.tb.isVisible():
                self.tb.show()
                self.hide_timer.start(4000)

    def _msg(self, m):
        t = m.get("t")
        if t == "progress":
            arrow = "⬆" if m["dir"] == "up" else "⬇"
            self.statusBar().showMessage(f"{arrow} {m['name']}  {m['pct']}%")
        elif t == "put_done":
            self.statusBar().showMessage(self.t("rd_sent_ok", path=m.get("path", "")), 8000)
        elif t == "done":
            self.statusBar().showMessage(self.t("rd_received_ok", path=m["path"]), 8000)
        elif t == "error":
            self.statusBar().showMessage(m.get("error", ""), 8000)

    def _status(self, st, info):
        if st in ("closed", "failed") and self.isVisible():
            QMessageBox.information(self, self.windowTitle(), self.t("rd_session_ended"))
            self.close()

    def _send_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, self.t("rd_send_files"))
        if paths:
            self.s.upload(paths)

    def _browse(self):
        if self.files_dlg is None:
            self.files_dlg = RemoteFilesDialog(self, self.s, self.t)
        self.files_dlg.show()
        self.files_dlg.raise_()

    def keyPressEvent(self, ev):
        self.view.keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        self.view.keyReleaseEvent(ev)

    def closeEvent(self, ev):
        self.s.status.disconnect(self._status)
        self.s.close()
        self.closed.emit(self)
        super().closeEvent(ev)
