"""GUI entry point: Qt application, engine thread, QML."""
from __future__ import annotations

import asyncio
import logging
import os
import sys

from . import i18n
from .config import LOCK_PATH, QML_DIR, Settings, ensure_dirs
from .logger import setup_logging
from .timers import enable_high_res_timer

log = logging.getLogger("combogram")


def _make_icon():  # type: ignore[no-untyped-def]
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap, QPolygonF
    pm = QPixmap(128, 128)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(QColor("#3390ec")))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(4, 4, 120, 120)
    p.setBrush(QBrush(QColor("white")))
    p.drawPolygon(QPolygonF([QPointF(30, 62), QPointF(98, 32), QPointF(82, 98), QPointF(60, 76), QPointF(48, 90),
                             QPointF(48, 72)]))
    p.end()
    return QIcon(pm)


def main(debug: bool = False) -> int:
    ensure_dirs()
    setup_logging(debug)
    enable_high_res_timer()
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    os.environ.setdefault("QSG_RENDER_LOOP", "threaded")

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

    from .core.bridge import Bridge
    from .core.segmenter import warmup
    from .core.single_instance import SingleInstance
    from .ui.controller import AppController

    fmt = QSurfaceFormat()
    fmt.setSwapInterval(1)            # vsync -> follows the monitor refresh rate (144 Hz etc.)
    QSurfaceFormat.setDefaultFormat(fmt)

    app = QApplication(sys.argv)
    app.setApplicationName("Combogram")
    app.setOrganizationName("Combogram")
    QQuickStyle.setStyle("Basic")
    icon = _make_icon()
    app.setWindowIcon(icon)

    lock = SingleInstance(LOCK_PATH)
    if not lock.acquire():
        QMessageBox.warning(None, "Combogram", i18n.tr("Combogram is already running. Close the other window first."))
        return 1

    settings = Settings()
    i18n.set_language(str(settings.get("language", "en")))

    bridge = Bridge()
    bridge.start()

    async def _warm() -> None:
        await asyncio.get_running_loop().run_in_executor(None, warmup)

    bridge.submit(_warm())

    controller = AppController(bridge, settings)
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon, app)
        tray.setToolTip("Combogram")
        tray.show()
        controller.tray = tray

    engine = QQmlApplicationEngine()
    engine.addImportPath(str(QML_DIR))
    engine.rootContext().setContextProperty("backend", controller)
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "main.qml")))
    if not engine.rootObjects():
        log.error("QML failed to load - see messages above")
        QMessageBox.critical(None, "Combogram", "The user interface failed to load. See logs/errors.log")
        lock.release()
        return 1

    app.aboutToQuit.connect(controller.shutdown)
    controller.start()
    code = app.exec()
    lock.release()
    return int(code)
