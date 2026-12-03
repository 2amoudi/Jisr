"""Jisr graphical interface (PySide6)."""
import logging
import os
import platform
import socket
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QLockFile, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QGuiApplication, QIcon,
                           QPainter, QPen, QRegularExpressionValidator)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QSlider, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import DEVELOPER, VERSION
from .config import (IS_LINUX, IS_WIN, Config, config_dir, linux_fix_permissions,
                     linux_permissions_ok, new_code, set_autostart)
from .core import HostController
from .i18n import LANGS, RTL, tr
from .net import Discovery, GuestClient, HostServer, local_ip

log = logging.getLogger("jisr")

ACCENT = "#0f766e"
ACCENT_DARK = "#115e59"
ACCENT_SOFT = "#ccfbf1"
AMBER = "#f59e0b"
SIDES = ("right", "left", "top", "bottom")


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(base, "assets", name)


def os_name():
    if IS_WIN:
        return "Windows"
    try:
        info = platform.freedesktop_os_release()
        return info.get("NAME", "Linux")
    except Exception:
        return "Linux"


def screen_size_physical():
    """Size of the whole desktop in physical pixels."""
    if IS_WIN:
        from .winapi import virtual_screen
        _, _, w, h = virtual_screen()
        return w, h
    scr = QGuiApplication.primaryScreen()
    geo = scr.virtualGeometry()
    dpr = scr.devicePixelRatio()
    return int(geo.width() * dpr), int(geo.height() * dpr)


# =========================================================== screen diagram
class ScreenMap(QWidget):
    sideClicked = Signal(str)

    def __init__(self, interactive):
        super().__init__()
        self.interactive = interactive
        self.setMinimumSize(380, 220)
        self.setMouseTracking(True)
        self.main_label = ""
        self.slots = {}        # side -> (label, state) state: selected|connected|active
        self.side_names = {}
        self.hover = None
        if interactive:
            self.setCursor(Qt.PointingHandCursor)

    def set_data(self, main_label, slots, side_names):
        self.main_label, self.slots, self.side_names = main_label, slots, side_names
        self.update()

    def _rects(self):
        w, h = self.width(), self.height()
        cw, ch = 124, 76
        sw, sh = 100, 60
        tw, th = 100, 52
        gap = 14
        c = QRectF((w - cw) / 2, (h - ch) / 2, cw, ch)
        return c, {
            "right": QRectF(c.right() + gap, c.center().y() - sh / 2, sw, sh),
            "left": QRectF(c.left() - gap - sw, c.center().y() - sh / 2, sw, sh),
            "top": QRectF(c.center().x() - tw / 2, c.top() - gap - th, tw, th),
            "bottom": QRectF(c.center().x() - tw / 2, c.bottom() + gap, tw, th),
        }

    def _monitor(self, p, r, fill, border, text, text_color, dashed=False, width=2.0):
        pen = QPen(QColor(border), width)
        if dashed:
            pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, 9, 9)
        p.setPen(QColor(text_color))
        f = QFont(self.font())
        f.setPointSizeF(max(f.pointSizeF() - 0.5, 8))
        p.setFont(f)
        p.drawText(r.adjusted(4, 2, -4, -2), Qt.AlignCenter | Qt.TextWordWrap, text)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, rects = self._rects()
        for side, r in rects.items():
            label, state = self.slots.get(side, (None, None))
            hovered = self.interactive and self.hover == side
            if state == "active":
                self._monitor(p, r, ACCENT, AMBER, label, "white", width=3)
            elif state in ("selected", "connected"):
                self._monitor(p, r, ACCENT_SOFT, ACCENT, label, ACCENT_DARK)
            else:
                self._monitor(p, r, "#f0fdfa" if hovered else "#ffffff",
                              ACCENT if hovered else "#cbd5e1",
                              self.side_names.get(side, ""), "#94a3b8", dashed=True, width=1.5)
        self._monitor(p, c, ACCENT, ACCENT_DARK, self.main_label, "white")
        p.setPen(QPen(QColor(ACCENT_DARK), 3))
        p.drawLine(int(c.center().x() - 14), int(c.bottom() + 5),
                   int(c.center().x() + 14), int(c.bottom() + 5))

    def mouseMoveEvent(self, ev):
        if not self.interactive:
            return
        _, rects = self._rects()
        hov = next((s for s, r in rects.items() if r.contains(ev.position())), None)
        if hov != self.hover:
            self.hover = hov
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, ev):
        if not self.interactive:
            return
        _, rects = self._rects()
        for side, r in rects.items():
            if r.contains(ev.position()):
                self.sideClicked.emit(side)


# ================================================================== bridge
class Bridge(QObject):
    event = Signal(str, object)


# ============================================================== about box
class AboutDialog(QDialog):
    def __init__(self, parent, lang):
        super().__init__(parent)
        self.setWindowTitle(tr("about", lang))
        self.setLayoutDirection(Qt.RightToLeft if lang in RTL else Qt.LeftToRight)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(QIcon(resource("icon.png")).pixmap(72, 72))
        icon.setAlignment(Qt.AlignCenter)
        lay.addWidget(icon)
        title = QLabel(f"<b style='font-size:20pt;color:{ACCENT}'>{tr('app_name', lang)}</b>")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        for text in (tr("tagline", lang), f"{tr('version', lang)} {VERSION}", tr("free_note", lang)):
            lb = QLabel(text)
            lb.setAlignment(Qt.AlignCenter)
            lb.setWordWrap(True)
            lay.addWidget(lb)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        lay.addWidget(line)
        grid = QGridLayout()
        rows = [
            (tr("developer", lang), DEVELOPER.get(lang, DEVELOPER["en"])),
            (tr("phone", lang), f"<a href='tel:{DEVELOPER['phone']}'>{DEVELOPER['phone']}</a>"),
            (tr("website", lang),
             f"<a href='{DEVELOPER['website']}'>{DEVELOPER['website_label']}</a>"),
        ]
        for i, (k, v) in enumerate(rows):
            kl = QLabel(f"<b>{k}</b>")
            vl = QLabel(v)
            vl.setOpenExternalLinks(True)
            vl.setTextInteractionFlags(Qt.TextBrowserInteraction)
            grid.addWidget(kl, i, 0)
            grid.addWidget(vl, i, 1)
        lay.addLayout(grid)
        btn = QPushButton(tr("close", lang))
        btn.clicked.connect(self.accept)
        lay.addWidget(btn)
        self.setMinimumWidth(380)


# ============================================================ main window
STYLE = f"""
QMainWindow, QWidget#root {{ background: #f8fafc; }}
QLabel#title {{ font-size: 22pt; font-weight: 700; color: {ACCENT}; }}
QLabel#tagline {{ color: #475569; }}
QLabel#section {{ font-weight: 700; color: #0f172a; }}
QLabel#muted {{ color: #64748b; }}
QLabel#code {{ font-size: 22pt; font-weight: 700; color: {ACCENT_DARK};
               letter-spacing: 4px; font-family: Consolas, 'DejaVu Sans Mono', monospace; }}
QLabel#status {{ padding: 8px 10px; border-radius: 8px; background: #e2e8f0; color: #0f172a; }}
QLabel#status[state="ok"] {{ background: #dcfce7; color: #14532d; }}
QLabel#status[state="busy"] {{ background: #fef9c3; color: #713f12; }}
QLabel#status[state="bad"] {{ background: #fee2e2; color: #7f1d1d; }}
QFrame#card {{ background: white; border: 1px solid #e2e8f0; border-radius: 12px; }}
QFrame#banner {{ background: #fff7ed; border: 1px solid #fdba74; border-radius: 10px; }}
QPushButton {{ padding: 7px 14px; border-radius: 8px; border: 1px solid #cbd5e1;
               background: white; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border: none;
                       font-weight: 700; padding: 10px 18px; }}
QPushButton#primary:hover {{ background: {ACCENT_DARK}; }}
QPushButton#danger {{ background: #b91c1c; color: white; border: none;
                      font-weight: 700; padding: 10px 18px; }}
QPushButton#role {{ text-align: center; padding: 10px 6px; border: 2px solid #e2e8f0;
                    border-radius: 12px; background: white; }}
QPushButton#role:checked {{ border-color: {ACCENT}; background: #f0fdfa; }}
QPushButton#link {{ border: none; background: transparent; color: {ACCENT}; padding: 2px; }}
QLineEdit {{ padding: 7px; border: 1px solid #cbd5e1; border-radius: 8px; background: white; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QListWidget {{ border: 1px solid #e2e8f0; border-radius: 8px; background: white; }}
QListWidget::item {{ padding: 6px; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; color: #0f172a; }}
QComboBox {{ padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 6px; background: white; }}
"""


class MainWindow(QMainWindow):
    def __init__(self, cfg, start_minimized=False):
        super().__init__()
        self.cfg = cfg
        self.lang = cfg["lang"]
        self.bridge = Bridge()
        self.bridge.event.connect(self._on_event)
        self.ctrl = None
        self.server = None
        self.capture = None
        self.client = None
        self.injector = None
        self.guest_state = ("idle", None)
        self.quitting = False
        self.tray_hint_shown = False
        self.hostname = socket.gethostname()
        self.os_name = os_name()
        self.discovery = Discovery()
        self.discovery.start()

        self.setWindowIcon(QIcon(resource("icon.png")))
        self.setStyleSheet(STYLE)
        self._build()
        self._build_tray()
        self.retranslate()
        if cfg.get("page") == "remote":
            self.role_group.button(2).setChecked(True)
            self._set_role("remote", save=False)
        else:
            self.role_group.button(0 if cfg["role"] == "host" else 1).setChecked(True)
            self._set_role(cfg["role"], save=False)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_found)
        self.timer.start(1500)

        if cfg.get("autoresume") and cfg.get("was_running"):
            QTimer.singleShot(400, self._resume)
        if not (start_minimized and self.tray):
            self.show()

    # ------------------------------------------------------------- layout
    def _build(self):
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 12)
        outer.setSpacing(10)

        head = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(QIcon(resource("icon.png")).pixmap(48, 48))
        head.addWidget(icon)
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        self.title = QLabel(objectName="title")
        self.tagline = QLabel(objectName="tagline")
        tbox.addWidget(self.title)
        tbox.addWidget(self.tagline)
        head.addLayout(tbox, 1)
        from PySide6.QtWidgets import QComboBox
        self.lang_box = QComboBox()
        for code, name in LANGS:
            self.lang_box.addItem(name, code)
        self.lang_box.setCurrentIndex([c for c, _ in LANGS].index(self.lang))
        self.lang_box.currentIndexChanged.connect(self._lang_changed)
        head.addWidget(self.lang_box, 0, Qt.AlignTop)
        outer.addLayout(head)

        # Linux permission banner
        self.banner = QFrame(objectName="banner")
        bl = QHBoxLayout(self.banner)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        self.banner_btn = QPushButton(objectName="primary")
        self.banner_btn.clicked.connect(self._fix_perms)
        bl.addWidget(self.banner_text, 1)
        bl.addWidget(self.banner_btn)
        self.banner.hide()
        outer.addWidget(self.banner)

        # role selector
        roles = QHBoxLayout()
        self.role_group = QButtonGroup(self)
        self.role_btns = []
        for i, role in enumerate(("host", "guest", "remote")):
            b = QPushButton(objectName="role")
            b.setCheckable(True)
            b.setMinimumHeight(64)
            b.setMinimumWidth(150)
            b.clicked.connect(lambda _=False, r=role: self._set_role(r))
            self.role_group.addButton(b, i)
            self.role_btns.append(b)
            roles.addWidget(b)
        outer.addLayout(roles)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_host())
        self.stack.addWidget(self._build_guest())
        from .rd_gui import RemotePage
        self.remote = RemotePage(self)
        self.stack.addWidget(self.remote)
        outer.addWidget(self.stack, 1)

        # footer
        foot = QHBoxLayout()
        opts = QVBoxLayout()
        self.cb_autostart = QCheckBox()
        self.cb_autostart.setChecked(bool(self.cfg["autostart"]))
        self.cb_autostart.toggled.connect(self._autostart_changed)
        self.cb_resume = QCheckBox()
        self.cb_resume.setChecked(bool(self.cfg["autoresume"]))
        self.cb_resume.toggled.connect(lambda v: self._save(autoresume=v))
        opts.addWidget(self.cb_autostart)
        opts.addWidget(self.cb_resume)
        foot.addLayout(opts, 1)
        credit = QVBoxLayout()
        self.credit = QLabel()
        self.credit.setObjectName("muted")
        self.credit.setOpenExternalLinks(True)
        self.about_btn = QPushButton(objectName="link")
        self.about_btn.clicked.connect(lambda: AboutDialog(self, self.lang).exec())
        credit.addWidget(self.credit, 0, Qt.AlignRight)
        credit.addWidget(self.about_btn, 0, Qt.AlignRight)
        foot.addLayout(credit)
        outer.addLayout(foot)
        self.resize(680, 820)

    def _card(self):
        f = QFrame(objectName="card")
        lay = QVBoxLayout(f)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        return f, lay

    def _build_host(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card, cl = self._card()
        grid = QGridLayout()
        self.h_name_k, self.h_ip_k, self.h_code_k = QLabel(), QLabel(), QLabel()
        for lb in (self.h_name_k, self.h_ip_k, self.h_code_k):
            lb.setObjectName("muted")
        self.h_name_v = QLabel(self.hostname)
        self.h_ip_v = QLabel(local_ip())
        self.h_ip_v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.h_code_v = QLabel(objectName="code")
        self.h_code_v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.h_newcode = QPushButton()
        self.h_newcode.clicked.connect(self._new_code)
        grid.addWidget(self.h_name_k, 0, 0)
        grid.addWidget(self.h_name_v, 0, 1)
        grid.addWidget(self.h_ip_k, 1, 0)
        grid.addWidget(self.h_ip_v, 1, 1)
        grid.addWidget(self.h_code_k, 2, 0, Qt.AlignVCenter)
        self.h_code_v.setMinimumHeight(48)
        self.h_code_v.setLayoutDirection(Qt.LeftToRight)
        grid.addWidget(self.h_code_v, 2, 1, Qt.AlignVCenter)
        grid.addWidget(self.h_newcode, 2, 2, Qt.AlignVCenter)
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(6)
        cl.addLayout(grid)
        self.h_hint = QLabel(objectName="muted")
        self.h_hint.setWordWrap(True)
        cl.addWidget(self.h_hint)
        lay.addWidget(card)

        card2, cl2 = self._card()
        self.h_map_title = QLabel(objectName="section")
        cl2.addWidget(self.h_map_title)
        self.h_map = ScreenMap(interactive=False)
        cl2.addWidget(self.h_map, 1)
        lay.addWidget(card2, 1)

        self.h_status = QLabel(objectName="status")
        self.h_status.setWordWrap(True)
        lay.addWidget(self.h_status)

        if IS_LINUX:
            sp = QHBoxLayout()
            self.h_speed_k = QLabel()
            self.h_speed = QSlider(Qt.Horizontal)
            self.h_speed.setRange(30, 300)
            self.h_speed.setValue(int(float(self.cfg.get("speed", 1.0)) * 100))
            self.h_speed.valueChanged.connect(lambda v: self._save(speed=v / 100))
            sp.addWidget(self.h_speed_k)
            sp.addWidget(self.h_speed, 1)
            lay.addLayout(sp)
        else:
            self.h_speed_k = None

        self.h_hotkey = QLabel(objectName="muted")
        self.h_hotkey.setWordWrap(True)
        lay.addWidget(self.h_hotkey)

        self.h_btn = QPushButton(objectName="primary")
        self.h_btn.clicked.connect(self._toggle_host)
        lay.addWidget(self.h_btn)
        return page

    def _build_guest(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card, cl = self._card()
        self.g_found_title = QLabel(objectName="section")
        cl.addWidget(self.g_found_title)
        self.g_list = QListWidget()
        self.g_list.setMaximumHeight(110)
        self.g_list.itemClicked.connect(self._pick_found)
        cl.addWidget(self.g_list)
        self.g_ip = QLineEdit(self.cfg.get("last_host", ""))
        self.g_ip.setLayoutDirection(Qt.LeftToRight)
        cl.addWidget(self.g_ip)
        self.g_code_k = QLabel(objectName="section")
        cl.addWidget(self.g_code_k)
        self.g_code = QLineEdit(self.cfg.get("last_code", ""))
        self.g_code.setValidator(QRegularExpressionValidator(r"\d{0,6}"))
        self.g_code.setLayoutDirection(Qt.LeftToRight)
        self.g_code.setAlignment(Qt.AlignCenter)
        f = self.g_code.font()
        f.setPointSize(f.pointSize() + 6)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 6)
        self.g_code.setFont(f)
        cl.addWidget(self.g_code)
        lay.addWidget(card)

        card2, cl2 = self._card()
        self.g_pos_title = QLabel(objectName="section")
        self.g_pos_title.setWordWrap(True)
        cl2.addWidget(self.g_pos_title)
        self.g_map = ScreenMap(interactive=True)
        self.g_map.sideClicked.connect(self._side_clicked)
        cl2.addWidget(self.g_map)
        lay.addWidget(card2, 1)

        self.g_status = QLabel(objectName="status")
        self.g_status.setWordWrap(True)
        lay.addWidget(self.g_status)
        self.g_btn = QPushButton(objectName="primary")
        self.g_btn.clicked.connect(self._toggle_guest)
        lay.addWidget(self.g_btn)
        return page

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(QIcon(resource("icon.png")), self)
        menu = QMenu()
        self.act_show = QAction(self)
        self.act_show.triggered.connect(self._show_window)
        self.act_quit = QAction(self)
        self.act_quit.triggered.connect(self._quit)
        menu.addAction(self.act_show)
        menu.addSeparator()
        menu.addAction(self.act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_window() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    # ---------------------------------------------------------- texts
    def t(self, key, **kw):
        return tr(key, self.lang, **kw)

    def retranslate(self):
        rtl = self.lang in RTL
        QApplication.instance().setLayoutDirection(Qt.RightToLeft if rtl else Qt.LeftToRight)
        self.setWindowTitle(f"{self.t('app_name')} — {self.t('tagline')}")
        self.title.setText(self.t("app_name") if self.lang != "en" else "Jisr  جسر")
        self.tagline.setText(self.t("tagline"))
        self.role_btns[0].setText(f"{self.t('role_host')}\n{self.t('role_host_desc')}")
        self.role_btns[1].setText(f"{self.t('role_guest')}\n{self.t('role_guest_desc')}")
        self.role_btns[2].setText(f"{self.t('role_remote')}\n{self.t('role_remote_desc')}")
        self.remote.retranslate()
        self.h_name_k.setText(self.t("device_name"))
        self.h_ip_k.setText(self.t("ip_address"))
        self.h_code_k.setText(self.t("pair_code"))
        code = self.cfg["code"]
        self.h_code_v.setText(f"{code[:3]} {code[3:]}")
        self.h_newcode.setText(self.t("new_code"))
        self.h_hint.setText(self.t("host_hint"))
        self.h_map_title.setText(self.t("host_map"))
        self.h_hotkey.setText(self.t("hotkey_hint"))
        if self.h_speed_k:
            self.h_speed_k.setText(self.t("speed"))
        self.g_found_title.setText(self.t("found_hosts"))
        self.g_ip.setPlaceholderText(self.t("manual_ip"))
        self.g_code_k.setText(self.t("enter_code"))
        self.g_code.setPlaceholderText("000000")
        self.g_pos_title.setText(self.t("screen_position"))
        self.cb_autostart.setText(self.t("autostart"))
        self.cb_resume.setText(self.t("autoresume"))
        self.credit.setText(f"{self.t('dev_by')}: {DEVELOPER.get(self.lang, DEVELOPER['en'])} · "
                            f"<a href='{DEVELOPER['website']}' style='color:{ACCENT}'>"
                            f"{DEVELOPER['website_label']}</a>")
        self.about_btn.setText(self.t("about"))
        self.banner_text.setText(self.t("perm_title"))
        self.banner_btn.setText(self.t("perm_button"))
        if self.tray:
            self.tray.setToolTip(self.t("app_name"))
            self.act_show.setText(self.t("tray_show"))
            self.act_quit.setText(self.t("tray_quit"))
        self._refresh_host()
        self._refresh_guest()
        self._refresh_found()

    def _side_names(self):
        return {s: self.t("side_" + s) for s in SIDES}

    # ---------------------------------------------------------- helpers
    def _save(self, **kw):
        self.cfg.update(kw)
        self.cfg.save()

    def _set_status(self, label, text, state=""):
        label.setText(text)
        label.setProperty("state", state)
        label.style().unpolish(label)
        label.style().polish(label)

    def _lang_changed(self, idx):
        self.lang = self.lang_box.itemData(idx)
        self._save(lang=self.lang)
        self.retranslate()

    def _autostart_changed(self, on):
        try:
            set_autostart(on)
        except OSError as ex:
            log.warning("autostart: %s", ex)
        self._save(autostart=on)

    def _set_role(self, role, save=True):
        if role == "remote":
            self.stack.setCurrentIndex(2)
            if save:
                self._save(page="remote")
            self._check_perms()
            return
        if save:
            self.cfg["page"] = "kvm"
        busy = self.server is not None or self.client is not None
        if busy and role != self.cfg["role"]:
            self.role_group.button(0 if self.cfg["role"] == "host" else 1).setChecked(True)
            self.stack.setCurrentIndex(0 if self.cfg["role"] == "host" else 1)
            QMessageBox.information(self, self.t("app_name"), self.t("switch_role_running"))
            return
        self.stack.setCurrentIndex(0 if role == "host" else 1)
        self.role_group.button(0 if role == "host" else 1).setChecked(True)
        self._refresh_found()
        if save:
            self._save(role=role)
        self._check_perms()

    def _check_perms(self):
        role = "guest" if self.stack.currentIndex() == 2 else self.cfg["role"]
        if IS_LINUX and not linux_permissions_ok(role):
            self.banner.show()
            return False
        self.banner.hide()
        return True

    def _fix_perms(self):
        ok = linux_fix_permissions()
        if ok and linux_permissions_ok("guest" if self.stack.currentIndex() == 2 else self.cfg["role"]):
            self.banner.hide()
        elif ok:
            QMessageBox.information(self, self.t("app_name"), self.t("perm_restart"))
        else:
            QMessageBox.warning(self, self.t("app_name"), self.t("perm_failed"))

    def _resume(self):
        if self.cfg["role"] == "host" and self.server is None:
            self._start_host()
        elif self.cfg["role"] == "guest" and self.client is None and self.g_ip.text():
            self._start_guest()

    # ---------------------------------------------------------- host
    def _new_code(self):
        self._save(code=new_code())
        self.retranslate()

    def _toggle_host(self):
        if self.server:
            self._stop_host()
            self._save(was_running=False)
        else:
            self._start_host()

    def _start_host(self):
        if not self._check_perms():
            return
        self.ctrl = HostController(on_change=lambda: self.bridge.event.emit("host", None))
        self.server = HostServer(self.ctrl, self.hostname, lambda: self.cfg["code"], os_name())
        try:
            self.server.start()
        except OSError as ex:
            log.warning("cannot listen: %s", ex)
            self.server = None
            self._set_status(self.h_status, self.t("port_busy"), "bad")
            return
        try:
            if IS_WIN:
                from .capture_win import WinCapture
                self.capture = WinCapture(self.ctrl)
            else:
                from .capture_linux import LinuxCapture
                self.capture = LinuxCapture(self.ctrl, screen_size_physical(),
                                            lambda: float(self.cfg.get("speed", 1.0)))
            self.capture.start()
        except Exception as ex:
            log.exception("capture failed")
            self.server.stop()
            self.server = None
            self.capture = None
            self._set_status(self.h_status, self.t("host_error", err=ex), "bad")
            return
        self._save(was_running=True, role="host")
        self.h_ip_v.setText(local_ip())
        self._refresh_host()

    def _stop_host(self):
        if self.capture:
            self.capture.stop()
            self.capture = None
        if self.server:
            self.server.stop()
            self.server = None
        self.ctrl = None
        self._refresh_host()

    def _refresh_host(self):
        names = self._side_names()
        slots = {}
        if self.ctrl:
            for side, g in list(self.ctrl.guests.items()):
                slots[side] = (g.name, "active" if self.ctrl.active == side else "connected")
        self.h_map.set_data(self.t("this_label"), slots, names)
        if not self.server:
            self._set_status(self.h_status, self.t("host_stopped"))
            self.h_btn.setText(self.t("start_host"))
            self.h_btn.setObjectName("primary")
        else:
            self.h_btn.setText(self.t("stop_host"))
            self.h_btn.setObjectName("danger")
            g = self.ctrl.active_guest() if self.ctrl else None
            if g:
                self._set_status(self.h_status, self.t("host_remote", name=g.name), "ok")
            elif slots:
                self._set_status(self.h_status, self.t("host_local", n=len(slots)), "ok")
            else:
                self._set_status(self.h_status, self.t("host_waiting"), "busy")
        self.h_btn.style().unpolish(self.h_btn)
        self.h_btn.style().polish(self.h_btn)

    # ---------------------------------------------------------- guest
    def _side_clicked(self, side):
        if self.client:
            return
        self._save(side=side)
        self._refresh_guest()

    def _pick_found(self, item):
        host = item.data(Qt.UserRole)
        if host:
            self.g_ip.setText(host["ip"])
            self._save(last_host_name=host["name"])

    def _refresh_found(self):
        if self.stack.currentIndex() != 1:
            return
        hosts = self.discovery.current()
        current = self.g_ip.text().strip()
        self.g_list.clear()
        if not hosts:
            it = QListWidgetItem(self.t("searching"))
            it.setFlags(Qt.NoItemFlags)
            self.g_list.addItem(it)
            return
        for h in hosts:
            it = QListWidgetItem(f"{h['name']}   ·   {h['ip']}   ·   {h['os']}")
            it.setData(Qt.UserRole, h)
            self.g_list.addItem(it)
            if h["ip"] == current:
                it.setSelected(True)

    def _toggle_guest(self):
        if self.client:
            self._stop_guest()
            self._save(was_running=False)
        else:
            self._start_guest()

    def _start_guest(self):
        if not self._check_perms():
            return
        host = self.g_ip.text().strip()
        code = self.g_code.text().strip()
        if not host:
            self._set_status(self.g_status, self.t("need_host_ip"), "bad")
            return
        if len(code) != 6:
            self._set_status(self.g_status, self.t("need_code"), "bad")
            return
        try:
            if IS_WIN:
                from .inject_win import WinInjector
                self.injector = WinInjector()
            else:
                from .inject_linux import UInputInjector
                w, h = screen_size_physical()
                self.injector = UInputInjector(w, h)
        except Exception as ex:
            log.exception("injector")
            self._set_status(self.g_status, self.t("host_error", err=ex), "bad")
            return
        self._save(last_host=host, last_code=code, role="guest", was_running=True)
        self.client = GuestClient(host, code, self.cfg["side"], self.hostname, self.injector,
                                  os_name(),
                                  lambda st, info: self.bridge.event.emit("guest", (st, info)))
        self.client.start()
        self._refresh_guest()

    def _stop_guest(self):
        if self.client:
            self.client.stop()
            self.client = None
        if self.injector:
            try:
                self.injector.close()
            except Exception:
                pass
            self.injector = None
        self.guest_state = ("idle", None)
        self._refresh_guest()

    def _refresh_guest(self):
        side = self.cfg.get("side", "right")
        st, info = self.guest_state
        state = "active" if st == "connected" else "selected"
        self.g_map.set_data(self.t("main_label"), {side: (self.t("this_label"), state)},
                            self._side_names())
        busy = self.client is not None
        for w in (self.g_ip, self.g_code, self.g_list):
            w.setEnabled(not busy)
        self.g_btn.setText(self.t("disconnect") if busy else self.t("connect"))
        self.g_btn.setObjectName("danger" if busy else "primary")
        self.g_btn.style().unpolish(self.g_btn)
        self.g_btn.style().polish(self.g_btn)
        texts = {
            "idle": (self.t("g_idle"), ""),
            "connecting": (self.t("g_connecting"), "busy"),
            "connected": (self.t("g_connected", name=info or ""), "ok"),
            "retrying": (self.t("g_retrying"), "busy"),
            "wrong_code": (self.t("g_wrong_code"), "bad"),
            "version": (self.t("g_version"), "bad"),
        }
        text, s = texts.get(st, texts["idle"])
        self._set_status(self.g_status, text, s)

    # ---------------------------------------------------------- events
    def _on_event(self, kind, payload):
        if kind == "host":
            self._refresh_host()
        elif kind == "guest":
            st, info = payload
            if st == "stopped":
                if self.guest_state[0] in ("wrong_code", "version"):
                    keep = self.guest_state
                    self._stop_guest()
                    self.guest_state = keep
                    self._refresh_guest()
                return
            self.guest_state = (st, info)
            self._refresh_guest()

    # ---------------------------------------------------------- window
    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, ev):
        if self.tray and not self.quitting:
            ev.ignore()
            self.hide()
            if not self.tray_hint_shown:
                self.tray.showMessage(self.t("app_name"), self.t("tray_bg"),
                                      QSystemTrayIcon.Information, 4000)
                self.tray_hint_shown = True
            return
        self._shutdown()
        ev.accept()

    def _shutdown(self):
        self.remote.shutdown()
        self._stop_host()
        self._stop_guest()
        self.discovery.stop()

    def _quit(self):
        self.quitting = True
        self._shutdown()
        QApplication.instance().quit()


# ===================================================================== main
def setup_logging():
    handler = RotatingFileHandler(os.path.join(config_dir(), "jisr.log"),
                                  maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main(argv=None):
    argv = sys.argv if argv is None else argv
    setup_logging()
    app = QApplication(argv)
    app.setApplicationName("Jisr")
    app.setApplicationDisplayName("Jisr")
    app.setDesktopFileName("jisr")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon(resource("icon.png")))
    font = app.font()
    if IS_WIN:
        font.setFamily("Segoe UI")
    font.setPointSize(max(font.pointSize(), 10))
    app.setFont(font)

    cfg = Config()
    lock = QLockFile(os.path.join(config_dir(), "jisr.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "Jisr", tr("already_running", cfg["lang"]))
        return 0

    win = MainWindow(cfg, start_minimized="--minimized" in argv)
    if not win.tray:
        app.setQuitOnLastWindowClosed(True)
    code = app.exec()
    lock.unlock()
    return code
