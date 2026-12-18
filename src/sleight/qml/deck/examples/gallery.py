"""Controller-free kit example. Requires PySide6; no preferences are saved."""
from pathlib import Path
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
app=QGuiApplication(sys.argv)
app.setOrganizationName('Command Deck')
app.setApplicationName('component-gallery')
QQuickStyle.setStyle('Basic')
engine=QQmlApplicationEngine()
engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name('ComponentGallery.qml'))))
if not engine.rootObjects():
    raise SystemExit(1)
raise SystemExit(app.exec())
