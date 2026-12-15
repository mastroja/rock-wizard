"""Read .sng chart packages (Chorus Encore's download format; the SngFileFormat spec): one file holding a
chart's song.ini values and its files (notes.mid / notes.chart, audio stems, album art), each file's
bytes masked with a 16-byte key.

  read(path) -> (ini: dict, files: {name: bytes})
  unpack(path, folder, skip=(".mp4", ...)) -> writes song.ini plus the files into folder

Only names without folders are written (a package can't place files outside the folder it's unpacked to).
"""
import struct
from pathlib import Path

import numpy as np

SKIP = (".mp4", ".webm", ".avi", ".mkv", ".m4v", ".png", ".jpg", ".jpeg")  # video and art: not needed for training


def _index(b: bytes):
    if b[:6] != b"SNGPKG":
        raise ValueError("not an SNG package")
    version, = struct.unpack_from("<I", b, 6)
    mask = np.frombuffer(b[10:26], np.uint8)
    at = 26
    meta_len, meta_count = struct.unpack_from("<QQ", b, at)
    at += 16
    ini = {}
    for _ in range(meta_count):
        kl, = struct.unpack_from("<i", b, at); at += 4
        k = b[at:at + kl].decode("utf-8", "replace"); at += kl
        vl, = struct.unpack_from("<i", b, at); at += 4
        ini[k] = b[at:at + vl].decode("utf-8", "replace"); at += vl
    _, count = struct.unpack_from("<QQ", b, at)
    at += 16
    files = []
    for _ in range(count):
        nl = b[at]; at += 1
        name = b[at:at + nl].decode("utf-8", "replace"); at += nl
        size, offset = struct.unpack_from("<QQ", b, at); at += 16
        if offset + size > len(b):
            raise ValueError(f"{name} runs past the end of the package")
        files.append((name, size, offset))
    return version, mask, ini, files


def _unmask(data: bytes, mask: np.ndarray) -> bytes:
    i = np.arange(len(data), dtype=np.uint64)
    key = mask[(i % 16).astype(np.int64)] ^ (i & 0xFF).astype(np.uint8)
    return (np.frombuffer(data, np.uint8) ^ key).tobytes()


def read(path, skip=SKIP):
    b = Path(path).read_bytes()
    _, mask, ini, index = _index(b)
    files = {}
    for name, size, offset in index:
        if name.lower().endswith(skip):
            continue
        files[name] = _unmask(b[offset:offset + size], mask)
    return ini, files


def unpack(path, folder, skip=SKIP) -> list[str]:
    ini, files = read(path, skip)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["[song]"] + [f"{k} = {v}" for k, v in ini.items()]
    (folder / "song.ini").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = ["song.ini"]
    for name, data in files.items():
        safe = Path(name).name
        if safe != name or safe in ("", ".", "..") or safe.lower() == "song.ini":
            continue
        (folder / safe).write_bytes(data)
        out.append(safe)
    return out
