# PyInstaller spec - builds Jisr for the current platform:  pyinstaller jisr.spec
import os
import re
import sys

block_cipher = None
is_win = sys.platform == "win32"
hidden = ["jisr.capture_win", "jisr.inject_win", "jisr.winapi"] if is_win else \
         ["jisr.capture_linux", "jisr.inject_linux"]
hidden += ["jisr.rd_gui", "jisr.rd_host", "jisr.rd_viewer", "jisr.rd_media", "jisr.rd_proto",
           "jisr.rd_files", "jisr.p2p", "mss"]
native = os.path.join("jisr", "native", "win64" if is_win else "linux")

a = Analysis(["main.py"], pathex=["."],
             datas=[("assets", "assets"), (native, native)],
             hiddenimports=hidden,
             excludes=["tkinter", "unittest", "pydoc", "doctest", "numpy", "av", "ssl", "_ssl",
                       "_hashlib", "lib2to3", "pydoc_data", "sqlite3", "_sqlite3", "curses",
                       "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
                       "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtOpenGL", "PySide6.QtSvg",
                       "PySide6.QtXml", "PySide6.QtConcurrent", "PySide6.QtPrintSupport"],
             cipher=block_cipher)

# ---- drop parts of Qt / Python that Jisr never uses (keeps the download small)
DROP = re.compile("|".join([
    r"translations[/\\]", r"plugins[/\\](tls|networkinformation|egldeviceintegrations|imageformats|"
    r"iconengines|generic|platforminputcontexts[/\\]libqtvirtualkeyboard)",
    r"platforms[/\\](libqeglfs|libqlinuxfb|libqminimal|libqvnc|libqvkkhrdisplay|libqoffscreen|"
    r"qminimal|qoffscreen|qdirect2d)",
    r"Qt6Network", r"Qt6EglFS", r"Qt6Svg", r"Qt6Pdf", r"Qt6Qml", r"Qt6Quick", r"Qt6VirtualKeyboard",
    r"opengl32sw\.dll", r"d3dcompiler_47\.dll", r"libcrypto", r"libssl", r"_ssl\.", r"_hashlib\.",
    r"_sqlite3", r"libsqlite", r"libreadline", r"readline\.", r"_curses", r"libncurses", r"libtinfo",
]), re.I)
a.binaries = [b for b in a.binaries if not DROP.search(b[0]) and not DROP.search(b[1] or "")]
a.datas = [d for d in a.datas if not DROP.search(d[0])]

if not is_win:
    # Use the distribution's own desktop libraries instead of bundling the build
    # machine's copies (keeps the package compatible with older Ubuntu releases).
    keep = re.compile(r"^lib(python|mpdec|ffi|z\.|bz2|lzma|b2|zstd)")
    def system_lib(src):
        return src.startswith(("/lib/", "/usr/lib/", "/lib64/", "/usr/lib64/")) and \
            not keep.match(os.path.basename(src))
    a.binaries = [b for b in a.binaries
                  if not system_lib(b[1]) and "platformthemes/libqgtk3" not in b[0]]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Jisr" if is_win else "jisr",
          console=False, upx=False, strip=not is_win,
          icon="assets/icon.ico" if is_win else None,
          version="packaging/windows/version_info.txt" if is_win else None)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, upx=False, strip=not is_win,
               name="Jisr" if is_win else "jisr")
