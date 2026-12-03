"""Settings, autostart and (Linux) permission helpers."""
import glob
import json
import locale
import os
import random
import shlex
import subprocess
import sys

IS_WIN = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


def config_dir():
    if IS_WIN:
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
        path = os.path.join(base, "Jisr")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
        path = os.path.join(base, "jisr")
    os.makedirs(path, exist_ok=True)
    return path


def new_code():
    return f"{random.SystemRandom().randint(0, 999999):06d}"


def system_language():
    try:
        lang = (locale.getlocale()[0] or os.environ.get("LANG", "")).lower()
    except Exception:
        lang = ""
    if IS_WIN:
        try:
            import ctypes
            lid = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
            return {0x01: "ar", 0x20: "ur"}.get(lid, "en")
        except Exception:
            pass
    if lang.startswith("ar"):
        return "ar"
    if lang.startswith("ur"):
        return "ur"
    return "en"


DEFAULTS = {
    "lang": None,
    "role": "host",
    "code": None,
    "side": "right",
    "last_host": "",
    "last_host_name": "",
    "last_code": "",
    "autostart": False,
    "autoresume": True,
    "was_running": False,
    "speed": 1.0,
    "page": "kvm",
    "rd_enabled": True,
    "rd_server": None,
    "rd_allow_requests": True,
    "rd_remember": True,
    "rd_recent": [],
    "rd_saved": {},
}


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        self.path = os.path.join(config_dir(), "settings.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.update(json.load(f))
        except (OSError, ValueError):
            pass
        if not self.get("lang"):
            self["lang"] = system_language()
        if self.get("rd_server") is None:
            from . import RELAY_SERVER
            self["rd_server"] = RELAY_SERVER
        if not self.get("code"):
            self["code"] = new_code()
        self.save()

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dict(self), f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass


# ------------------------------------------------------------------ autostart
def _launch_command():
    if getattr(sys, "frozen", False):
        exe = os.environ.get("APPIMAGE") or sys.executable
        return [exe, "--minimized"]
    main = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "main.py"))
    return [sys.executable, main, "--minimized"]


def set_autostart(enabled):
    cmd = _launch_command()
    if IS_WIN:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                             winreg.KEY_SET_VALUE)
        try:
            if enabled:
                winreg.SetValueEx(key, "Jisr", 0, winreg.REG_SZ,
                                  subprocess.list2cmdline(cmd))
            else:
                try:
                    winreg.DeleteValue(key, "Jisr")
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
    elif IS_LINUX:
        d = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                         "autostart")
        path = os.path.join(d, "jisr.desktop")
        if enabled:
            os.makedirs(d, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Jisr\n"
                        f"Exec={' '.join(shlex.quote(c) for c in cmd)}\n"
                        "Icon=jisr\nX-GNOME-Autostart-enabled=true\n")
        elif os.path.exists(path):
            os.remove(path)


# --------------------------------------------------------- Linux permissions
UDEV_RULES = (
    '# Jisr: let the logged-in user create virtual input devices and read input\n'
    'KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"\n'
    'SUBSYSTEM=="input", KERNEL=="event*", TAG+="uaccess"\n'
)


def linux_permissions_ok(role):
    if not IS_LINUX:
        return True
    if not os.access("/dev/uinput", os.W_OK):
        return False
    if role == "host":
        events = glob.glob("/dev/input/event*")
        return any(os.access(p, os.R_OK) for p in events)
    return True


def linux_fix_permissions():
    script = (
        "set -e\n"
        f"printf '%s' {shlex.quote(UDEV_RULES)} > /etc/udev/rules.d/70-jisr.rules\n"
        "echo uinput > /etc/modules-load.d/jisr-uinput.conf\n"
        "modprobe uinput || true\n"
        "udevadm control --reload-rules\n"
        "udevadm trigger --action=change --subsystem-match=misc --subsystem-match=input || true\n"
        "udevadm settle || true\n"
    )
    try:
        r = subprocess.run(["pkexec", "sh", "-c", script], timeout=180)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
