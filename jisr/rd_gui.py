"""Remote-desktop page of the main window, plus approval / password / banner dialogs."""
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from .rd_host import RemoteHostService
from .rd_proto import new_password_record

FAIL_KEYS = {"no_server": "rd_f_no_server", "server_unreachable": "rd_f_server",
             "offline": "rd_f_offline", "password": "rd_f_password", "denied": "rd_f_denied",
             "disabled": "rd_f_disabled", "wayland": "rd_f_wayland", "network": "rd_f_network"}


def fmt_id(i):
    i = str(i)
    # \u2066..\u2069 keeps the digit groups left-to-right inside Arabic/Urdu text
    return f"\u2066{i[:3]} {i[3:6]} {i[6:]}\u2069" if len(i) == 9 else f"\u2066{i}\u2069"


class RDBridge(QObject):
    event = Signal(str, object)


# ====================================================================== dialogs
class PasswordSetDialog(QDialog):
    def __init__(self, parent, t):
        super().__init__(parent)
        self.setWindowTitle(t("rd_set_password"))
        lay = QVBoxLayout(self)
        info = QLabel(t("rd_password_info"))
        info.setWordWrap(True)
        lay.addWidget(info)
        self.p1, self.p2 = QLineEdit(), QLineEdit()
        for w, ph in ((self.p1, t("rd_password")), (self.p2, t("rd_password_again"))):
            w.setEchoMode(QLineEdit.Password)
            w.setPlaceholderText(ph)
            lay.addWidget(w)
        self.err = QLabel()
        self.err.setStyleSheet("color:#b91c1c")
        lay.addWidget(self.err)
        row = QHBoxLayout()
        ok = QPushButton(t("rd_save"), objectName="primary")
        cancel = QPushButton(t("close"))
        ok.clicked.connect(lambda: self._ok(t))
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        self.setMinimumWidth(380)

    def _ok(self, t):
        if len(self.p1.text()) < 6:
            self.err.setText(t("rd_password_short"))
        elif self.p1.text() != self.p2.text():
            self.err.setText(t("rd_password_mismatch"))
        else:
            self.accept()


class ConnectDialog(QDialog):
    """Asks for an optional password, then shows progress until connected or failed."""

    def __init__(self, parent, t, target):
        super().__init__(parent)
        self.t = t
        self.setWindowTitle(t("rd_connect_to", id=fmt_id(target)))
        lay = QVBoxLayout(self)
        self.hint = QLabel(t("rd_password_optional"))
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText(t("rd_password"))
        lay.addWidget(self.pw)
        self.remember = QCheckBox(t("rd_remember"))
        self.remember.setChecked(True)
        lay.addWidget(self.remember)
        self.state = QLabel()
        self.state.setObjectName("status")
        self.state.setWordWrap(True)
        self.state.hide()
        lay.addWidget(self.state)
        row = QHBoxLayout()
        self.go = QPushButton(t("connect"), objectName="primary")
        self.cancel = QPushButton(t("rd_cancel"))
        self.cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(self.cancel)
        row.addWidget(self.go)
        lay.addLayout(row)
        self.setMinimumWidth(400)

    def set_state(self, text, kind=""):
        self.state.show()
        self.state.setText(text)
        self.state.setProperty("state", kind)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)


class IncomingDialog(QDialog):
    def __init__(self, t, name, vid, origin, timeout=30):
        super().__init__(None, Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setWindowTitle(t("rd_incoming_title"))
        from .gui import STYLE
        self.setStyleSheet(STYLE)
        self.result_ok = False
        lay = QVBoxLayout(self)
        who = f"<b>{name}</b>" + (f"  ({fmt_id(vid)})" if vid else "")
        lbl = QLabel(t("rd_incoming_text", who=who))
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        warn = QLabel(t("rd_incoming_warn"))
        warn.setWordWrap(True)
        warn.setStyleSheet("color:#92400e")
        lay.addWidget(warn)
        self.left = timeout
        self.count = QLabel()
        lay.addWidget(self.count)
        row = QHBoxLayout()
        deny = QPushButton(t("rd_deny"), objectName="danger")
        allow = QPushButton(t("rd_allow"), objectName="primary")
        deny.clicked.connect(self.reject)
        allow.clicked.connect(self._allow)
        row.addWidget(deny)
        row.addStretch(1)
        row.addWidget(allow)
        lay.addLayout(row)
        self.t = t
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self._tick()
        self.setMinimumWidth(420)

    def _allow(self):
        self.result_ok = True
        self.accept()

    def _tick(self):
        self.count.setText(self.t("rd_auto_deny", n=self.left))
        self.left -= 1
        if self.left < 0:
            self.reject()


class ActiveBanner(QWidget):
    """Always-on-top notice while someone controls this computer."""

    def __init__(self, t, on_disconnect):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet("QWidget#b{background:#7f1d1d;border-radius:10px} QLabel{color:white}"
                           "QPushButton{background:white;color:#7f1d1d;border:none;"
                           "border-radius:6px;padding:5px 12px;font-weight:700}")
        box = QFrame(self)
        box.setObjectName("b")
        lay = QHBoxLayout(box)
        self.lbl = QLabel()
        self.btn = QPushButton()
        self.btn.clicked.connect(on_disconnect)
        lay.addWidget(self.lbl)
        lay.addWidget(self.btn)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        self.t = t

    def show_for(self, names):
        self.lbl.setText("● " + self.t("rd_being_controlled", names="، ".join(names)))
        self.btn.setText(self.t("rd_disconnect"))
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - self.width() - 16, geo.bottom() - self.height() - 16)
        self.show()


# ====================================================================== page
class RemotePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.m = main
        self.cfg = main.cfg
        self.bridge = RDBridge()
        self.bridge.event.connect(self._on_event)
        self.sessions = []                     # open viewer windows
        self.state = "off"
        self.banner = ActiveBanner(self.m.t, self._disconnect_all)
        self.svc = RemoteHostService(self.cfg, main.hostname, main.os_name,
                                     lambda k, p: self.bridge.event.emit(k, p), self._ask)
        self._build()
        if self.cfg.get("rd_enabled", True):
            self.svc.start()

    # ---------------------------------------------------------------- layout
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card, cl = self.m._card()
        top = QHBoxLayout()
        self.id_k = QLabel(objectName="muted")
        self.id_v = QLabel(objectName="code")
        self.id_v.setLayoutDirection(Qt.LeftToRight)
        self.id_v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.copy_btn = QPushButton()
        self.copy_btn.clicked.connect(self._copy_id)
        top.addWidget(self.id_k)
        top.addWidget(self.id_v, 1)
        top.addWidget(self.copy_btn)
        cl.addLayout(top)
        self.net = QLabel(objectName="status")
        self.net.setWordWrap(True)
        cl.addWidget(self.net)
        self.enable = QCheckBox()
        self.enable.setChecked(self.cfg.get("rd_enabled", True))
        self.enable.toggled.connect(self._toggle_enabled)
        cl.addWidget(self.enable)
        pw_row = QHBoxLayout()
        self.pw_lbl = QLabel()
        self.pw_lbl.setWordWrap(True)
        self.pw_set = QPushButton()
        self.pw_set.clicked.connect(self._set_password)
        self.pw_del = QPushButton()
        self.pw_del.clicked.connect(self._remove_password)
        pw_row.addWidget(self.pw_lbl, 1)
        pw_row.addWidget(self.pw_set)
        pw_row.addWidget(self.pw_del)
        cl.addLayout(pw_row)
        self.active_row = QFrame()
        ar = QHBoxLayout(self.active_row)
        ar.setContentsMargins(0, 0, 0, 0)
        self.active_lbl = QLabel()
        self.active_lbl.setStyleSheet("color:#b91c1c;font-weight:700")
        self.active_btn = QPushButton(objectName="danger")
        self.active_btn.clicked.connect(self._disconnect_all)
        ar.addWidget(self.active_lbl, 1)
        ar.addWidget(self.active_btn)
        self.active_row.hide()
        cl.addWidget(self.active_row)
        lay.addWidget(card)

        card2, c2 = self.m._card()
        self.ctl_title = QLabel(objectName="section")
        c2.addWidget(self.ctl_title)
        row = QHBoxLayout()
        self.target = QLineEdit()
        self.target.setLayoutDirection(Qt.LeftToRight)
        self.target.returnPressed.connect(lambda: self.connect_to(self.target.text()))
        f = self.target.font()
        f.setPointSize(f.pointSize() + 3)
        self.target.setFont(f)
        self.go = QPushButton(objectName="primary")
        self.go.clicked.connect(lambda: self.connect_to(self.target.text()))
        row.addWidget(self.target, 1)
        row.addWidget(self.go)
        c2.addLayout(row)
        self.list_title = QLabel(objectName="muted")
        c2.addWidget(self.list_title)
        self.list = QListWidget()
        self.list.setMinimumHeight(110)
        self.list.itemClicked.connect(lambda it: it.data(Qt.UserRole) and
                                      self.target.setText(it.data(Qt.UserRole)))
        self.list.itemDoubleClicked.connect(lambda it: it.data(Qt.UserRole) and
                                            self.connect_to(it.data(Qt.UserRole)))
        c2.addWidget(self.list, 1)
        lay.addWidget(card2, 1)

        card3, c3 = self.m._card()
        srow = QGridLayout()
        self.srv_k = QLabel(objectName="muted")
        self.srv = QLineEdit(self.cfg.get("rd_server", ""))
        self.srv.setLayoutDirection(Qt.LeftToRight)
        self.srv_save = QPushButton()
        self.srv_save.clicked.connect(self._save_server)
        srow.addWidget(self.srv_k, 0, 0)
        srow.addWidget(self.srv, 0, 1)
        srow.addWidget(self.srv_save, 0, 2)
        srow.setColumnStretch(1, 1)
        c3.addLayout(srow)
        lay.addWidget(card3)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_list)
        self.timer.start(2000)

    def retranslate(self):
        t = self.m.t
        self.id_k.setText(t("rd_this_id"))
        self.id_v.setText(fmt_id(self.svc.device_id).strip("\u2066\u2069"))
        self.copy_btn.setText(t("rd_copy"))
        self.enable.setText(t("rd_enable"))
        self.ctl_title.setText(t("rd_control_other"))
        self.target.setPlaceholderText(t("rd_target_ph"))
        self.go.setText(t("connect"))
        self.list_title.setText(t("rd_list_title"))
        self.srv_k.setText(t("rd_server"))
        self.srv.setPlaceholderText("jisr.example.com")
        self.srv_save.setText(t("rd_save"))
        self.active_btn.setText(t("rd_disconnect_all"))
        self.banner.t = t
        self._refresh_pw()
        self._refresh_state()
        self._refresh_list()

    # ---------------------------------------------------------------- this computer
    def _copy_id(self):
        QGuiApplication.clipboard().setText(self.svc.device_id)
        self.copy_btn.setText("✓")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText(self.m.t("rd_copy")))

    def _toggle_enabled(self, on):
        self.m._save(rd_enabled=on)
        if on:
            self.svc.start()
        else:
            self.svc.stop()
        self._refresh_state()

    def _refresh_state(self):
        t = self.m.t
        st = self.svc.state if self.cfg.get("rd_enabled", True) else "off"
        text = {"online": (t("rd_st_online"), "ok"), "lan": (t("rd_st_lan"), "busy"),
                "off": (t("rd_st_off"), "")}.get(st, (t("rd_st_lan"), "busy"))
        self.m._set_status(self.net, *text)

    def _refresh_pw(self):
        t = self.m.t
        has = bool(self.cfg.get("rd_password"))
        self.pw_lbl.setText(t("rd_pw_on") if has else t("rd_pw_off"))
        self.pw_set.setText(t("rd_change_password") if has else t("rd_set_password"))
        self.pw_del.setText(t("rd_remove_password"))
        self.pw_del.setVisible(has)

    def _set_password(self):
        dlg = PasswordSetDialog(self, self.m.t)
        if dlg.exec():
            self.m._save(rd_password=new_password_record(dlg.p1.text()))
            self._refresh_pw()

    def _remove_password(self):
        self.cfg.pop("rd_password", None)
        self.cfg.save()
        self._refresh_pw()

    def _save_server(self):
        self.m._save(rd_server=self.srv.text().strip())
        if self.cfg.get("rd_enabled", True):
            self.svc.stop()
            self.svc.start()
        self._refresh_state()

    # ---------------------------------------------------------------- incoming
    def _ask(self, session):
        """Runs in a worker thread: ask the user on the GUI thread and wait."""
        ev = threading.Event()
        box = {"ok": False}
        self.bridge.event.emit("ask", (session, ev, box))
        ev.wait(35)
        return box["ok"]

    def _show_ask(self, session, ev, box):
        t = self.m.t
        dlg = IncomingDialog(t, session.viewer_name, session.viewer_id, session.origin)
        dlg.finished.connect(lambda _: (box.__setitem__("ok", dlg.result_ok), ev.set()))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        from PySide6.QtWidgets import QApplication
        QApplication.beep()

    def _disconnect_all(self):
        self.svc.disconnect_all()

    def _on_event(self, kind, payload):
        if kind == "ask":
            self._show_ask(*payload)
        elif kind == "status":
            if payload == "new_id":
                self.id_v.setText(fmt_id(self.svc.device_id).strip("\u2066\u2069"))
            self._refresh_state()
        elif kind == "sessions":
            names = [s.viewer_name for s in payload]
            if names:
                self.active_lbl.setText(self.m.t("rd_being_controlled", names="، ".join(names)))
                self.active_row.show()
                self.banner.show_for(names)
            else:
                self.active_row.hide()
                self.banner.hide()
        elif kind == "file_received":
            who, path = payload
            if self.m.tray:
                self.m.tray.showMessage(self.m.t("app_name"),
                                        self.m.t("rd_file_from", who=who, path=path),
                                        QSystemTrayIcon.Information, 6000)

    # ---------------------------------------------------------------- outgoing
    def _refresh_list(self):
        t = self.m.t
        self.list.clear()
        seen = set()
        for h in self.m.discovery.rd_current():
            if h["id"] == self.svc.device_id:
                continue
            it = QListWidgetItem(f"🖧  {h['name']}   ·   {fmt_id(h['id'])}   ·   {t('rd_on_lan')}")
            it.setData(Qt.UserRole, h["id"])
            self.list.addItem(it)
            seen.add(h["id"])
        for r in self.cfg.get("rd_recent", []):
            if r["id"] in seen:
                continue
            label = r.get("name") or r["id"]
            it = QListWidgetItem(f"🕘  {label}   ·   {fmt_id(r['id'])}")
            it.setData(Qt.UserRole, r["id"])
            self.list.addItem(it)
        if self.list.count() == 0:
            it = QListWidgetItem(t("rd_list_empty"))
            it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)

    def connect_to(self, target):
        from .rd_viewer import SessionWindow, ViewerSession
        t = self.m.t
        target = target.strip().replace(" ", "").strip("\u2066\u2069")
        if not target:
            return
        if target == self.svc.device_id:
            QMessageBox.information(self, t("app_name"), t("rd_self"))
            return
        dlg = ConnectDialog(self, t, target)
        saved = target in self.cfg.get("rd_saved", {})
        holder = {}

        def start():
            dlg.pw.setEnabled(False)
            dlg.go.setEnabled(False)
            self.cfg["rd_remember"] = dlg.remember.isChecked()
            s = ViewerSession(target, dlg.pw.text() or None, self.cfg, self.m.discovery,
                              self.m.hostname)
            holder["s"] = s

            def on_status(st, info):
                if st == "connecting":
                    dlg.set_state(t("rd_connecting"), "busy")
                elif st == "waiting":
                    dlg.set_state(t("rd_waiting"), "busy")
                elif st == "connected":
                    s.status.disconnect(on_status)
                    dlg.accept()
                    self._remember(target, info.get("name", ""))
                    title = f"{t('app_name')} — {info.get('name', '')} ({fmt_id(target)})"
                    win = SessionWindow(s, t, title)
                    win.closed.connect(lambda w: w in self.sessions and self.sessions.remove(w))
                    self.sessions.append(win)
                    win.show()
                elif st == "failed":
                    s.status.disconnect(on_status)
                    dlg.set_state(t(FAIL_KEYS.get(info, "rd_f_network")), "bad")
                    dlg.pw.setEnabled(True)
                    dlg.go.setEnabled(True)
                    if info == "password":
                        dlg.pw.clear()
                        dlg.pw.setFocus()
            s.status.connect(on_status)
            s.start()

        def cancel():
            s = holder.get("s")
            if s:
                s.close()
        dlg.go.clicked.connect(start)
        dlg.rejected.connect(cancel)
        if saved:
            dlg.hint.setText(t("rd_saved_pw"))
            dlg.show()
            start()
        else:
            dlg.show()

    def _remember(self, target, name):
        recent = [r for r in self.cfg.get("rd_recent", []) if r["id"] != target]
        recent.insert(0, {"id": target, "name": name})
        self.m._save(rd_recent=recent[:12])

    def shutdown(self):
        self.svc.stop()
        for w in list(self.sessions):
            w.close()
        self.banner.hide()
