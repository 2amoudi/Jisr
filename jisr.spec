# PyInstaller spec - builds Jisr for the current platform:  pyinstaller jisr.spec
import sys
block_cipher = None
is_win = sys.platform == "win32"
hidden = ["jisr.capture_win", "jisr.inject_win", "jisr.winapi", "dxcam", "comtypes"] if is_win else \
         ["jisr.capture_linux", "jisr.inject_linux"]
hidden += ["jisr.rd_gui", "jisr.rd_host", "jisr.rd_viewer", "jisr.rd_media", "jisr.rd_proto",
           "jisr.rd_files", "av", "numpy", "mss"]

a = Analysis(["main.py"], pathex=["."], datas=[("assets", "assets")], hiddenimports=hidden,
             excludes=["tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick",
                       "PySide6.QtPdf", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtOpenGL"],
             cipher=block_cipher)
if not is_win:
    # Use the distribution's own desktop libraries instead of bundling the build
    # machine's copies (keeps the package compatible with older Ubuntu releases).
    import os, re
    keep = re.compile(r"^lib(python|mpdec|ffi|z\.|bz2|lzma|sqlite|b2|zstd)")
    def system_lib(src):
        return src.startswith(("/lib/", "/usr/lib/", "/lib64/", "/usr/lib64/")) and \
            not keep.match(os.path.basename(src))
    a.binaries = [b for b in a.binaries
                  if not system_lib(b[1]) and "platformthemes/libqgtk3" not in b[0]]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Jisr" if is_win else "jisr",
          console=False, upx=False, icon="assets/icon.ico" if is_win else None,
          version="packaging/windows/version_info.txt" if is_win else None)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, upx=False, name="Jisr" if is_win else "jisr")
