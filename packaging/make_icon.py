"""Render the app glyph into packaging/peephole.ico (16/32/48/256 px). Run: uv run python packaging/make_icon.py"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtWidgets import QApplication

from peephole.ui import icons

SIZES = (16, 32, 48, 256)


def main() -> None:
    _app = QApplication([])
    pngs = []
    for s in SIZES:
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        icons.glyph_pixmap(s, "armed").save(buf, "PNG")
        pngs.append(bytes(ba))
    head = b"\x00\x00\x01\x00" + len(SIZES).to_bytes(2, "little")
    offset = 6 + 16 * len(SIZES)
    entries = b""
    for s, png in zip(SIZES, pngs):
        entries += bytes([s % 256, s % 256, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
        entries += len(png).to_bytes(4, "little") + offset.to_bytes(4, "little")
        offset += len(png)
    out = Path(__file__).with_name("peephole.ico")
    out.write_bytes(head + entries + b"".join(pngs))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
