"""Run with the bundled Qt runtime: python -m tests.check_kit."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QObject, QPoint, QUrl, Qt, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

messages=[]
qInstallMessageHandler(lambda mode,ctx,text: messages.append(text))
app=QGuiApplication([])
app.setOrganizationName('Command Deck')
app.setApplicationName('component-gallery')
QQuickStyle.setStyle('Basic')
engine=QQmlApplicationEngine()
engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name('ComponentGallery.qml'))))
w,=engine.rootObjects()
QTest.qWait(100)

def click(name):
    item=w.findChild(QQuickItem,name)
    p=item.mapToScene(QPoint(round(item.width()/2),round(item.height()/2))).toPoint()
    QTest.mouseClick(w,Qt.LeftButton,Qt.NoModifier,p)
    QTest.qWait(60)
    return item

with TemporaryDirectory() as tmp:
    assert w.property('mode')==0
    w.grabWindow().save(tmp+'/empty.png')
    click('stateButton')
    click('runButton')
    assert w.property('mode')==1
    assert w.findChild(QQuickItem,'runButton').property('checked')
    theme=w.findChild(QObject,'deckTheme')
    theme.setProperty('motionAllowed',True)
    QTest.qWait(300)
    phase=theme.property('phase')
    assert phase>0
    theme.setProperty('animateText',False)
    QTest.qWait(250)
    assert theme.property('phase')==phase
    field=click('number'); editor=field.property('contentItem')
    editor.selectAll()
    QTest.keyClick(w,Qt.Key_3)
    QTest.keyClick(w,Qt.Key_9)
    QTest.keyClick(w,Qt.Key_Return)
    assert field.property('value')==39
    assert not field.property('background').childItems(), 'numeric field must not add a border or underline'
    click('historyChoice')
    popup=w.findChild(QObject,'historyChoicePopup')
    assert popup.property('visible')
    QTest.keyClick(w,Qt.Key_Down)
    # Resize an OPEN menu: it must reposition and keep its scroll viewport inside.
    w.setWidth(560);w.setHeight(216);QTest.qWait(100)
    assert 0 <= popup.property('x') <= w.width()-popup.property('width')
    assert 0 <= popup.property('y') <= w.height()-popup.property('height')
    QTest.keyClick(w,Qt.Key_Return)
    assert not popup.property('visible')
    assert w.findChild(QQuickItem,'historyChoice').property('currentIndex')==1
    click('stateButton')
    assert w.property('mode')==2
    assert not w.findChild(QQuickItem,'runButton').isEnabled()
    click('settingsButton')
    assert w.findChild(QObject,'settingsMenu').property('visible')
    QTest.keyClick(w,Qt.Key_Escape)
assert not messages,messages
print('Component gallery: states, input, disabled controls, keyboard menus, open-menu resize and motion-off passed')
del engine
