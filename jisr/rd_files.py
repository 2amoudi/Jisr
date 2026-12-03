"""File-transfer helpers shared by host and viewer."""
import os
import struct

CHUNK = 128 * 1024


def downloads_dir():
    base = os.path.join(os.path.expanduser("~"), "Downloads")
    if not os.path.isdir(base):
        base = os.path.expanduser("~")
    path = os.path.join(base, "Jisr")
    os.makedirs(path, exist_ok=True)
    return path


def safe_name(name):
    name = os.path.basename(str(name).replace("\\", "/")).strip() or "file"
    for ch in '<>:"/\\|?*\x00':
        name = name.replace(ch, "_")
    return name[:200]


def unique_path(folder, name):
    base, ext = os.path.splitext(safe_name(name))
    path = os.path.join(folder, base + ext)
    i = 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{base} ({i}){ext}")
        i += 1
    return path


def list_dir(path):
    if not path:
        path = os.path.expanduser("~")
    path = os.path.abspath(path)
    entries = []
    try:
        names = os.listdir(path)
    except OSError as ex:
        return {"t": "ls_result", "path": path, "error": str(ex), "entries": [],
                "parent": os.path.dirname(path)}
    for n in names:
        if n.startswith("."):
            continue
        p = os.path.join(path, n)
        try:
            is_dir = os.path.isdir(p)
            size = 0 if is_dir else os.path.getsize(p)
        except OSError:
            continue
        entries.append({"name": n, "dir": is_dir, "size": size})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    roots = []
    if os.name == "nt":
        import string
        roots = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    return {"t": "ls_result", "path": path, "entries": entries[:5000],
            "parent": os.path.dirname(path) if os.path.dirname(path) != path else "",
            "roots": roots, "home": os.path.expanduser("~")}


def pack_chunk(tid, data):
    return struct.pack(">I", tid) + data


def unpack_chunk(payload):
    return struct.unpack(">I", payload[:4])[0], payload[4:]


class Incoming:
    """A file being received."""

    def __init__(self, folder, name, size):
        self.path = unique_path(folder, name)
        self.tmp = self.path + ".part"
        self.size = size
        self.done = 0
        self.f = open(self.tmp, "wb")

    def write(self, data):
        self.f.write(data)
        self.done += len(data)

    def finish(self):
        self.f.close()
        os.replace(self.tmp, self.path)
        return self.path

    def abort(self):
        try:
            self.f.close()
            os.remove(self.tmp)
        except OSError:
            pass
