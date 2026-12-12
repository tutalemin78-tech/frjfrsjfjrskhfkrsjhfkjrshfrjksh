"""Round avatars once, in a background thread.

The old QML masked every avatar with a MultiEffect (two offscreen render passes per avatar, ~100 in the chat list),
which made the UI stutter. Now the circle is baked into a small PNG when the avatar is downloaded and QML just draws
a plain Image. On any problem the original (square) file is returned, so an avatar never disappears.
"""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)
SIZE = 128


def round_avatar(src: Path, dst: Path, size: int = SIZE) -> Path:
    """Write a circular PNG next to the avatar. Returns `dst`, or `src` if anything fails."""
    try:
        if dst.exists() and dst.stat().st_size > 0 and dst.stat().st_mtime >= src.stat().st_mtime:
            return dst
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter, QPainterPath

        img = QImage(str(src))
        if img.isNull():
            return src
        side = min(img.width(), img.height())
        img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
        img = img.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        out = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addEllipse(0.0, 0.0, float(size), float(size))
        painter.setClipPath(path)
        painter.drawImage(0, 0, img)
        painter.end()
        tmp = dst.with_suffix(".tmp.png")
        if not out.save(str(tmp), "PNG"):
            return src
        tmp.replace(dst)
        return dst
    except Exception as exc:  # noqa: BLE001 - never lose an avatar because of a cosmetic step
        log.debug("avatar rounding failed for %s: %s", src, exc)
        return src
