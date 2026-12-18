import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

ApplicationWindow {
    id: window
    objectName: "gallery"
    width: 720; height: 244
    minimumWidth: 560; minimumHeight: 216
    visible: true
    title: "component gallery"
    property int mode: 0 // empty, active, disabled; fixture state only
    DeckTheme {
        id: deck
        motionAllowed: window.visible && window.active
        hasActiveText: run.checked && run.enabled
    }
    FontLoader { source: "../Pretendard-Bold.otf" }
    background: FacetSurface {}
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 11; spacing: 6
        DeckRibbon {
            theme: deck
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                Layout.fillWidth: true; spacing: 6
                DeckCombo {
                    objectName: "inputChoice"
                    theme: deck; arrowOnly: true
                    Layout.preferredWidth: 30
                    model: ["Input one", "Input two"]
                    menuWidth: 200
                    Accessible.name: "Input"
                }
                Label {
                    text: window.mode === 0 ? "" : "Example input"
                    Layout.fillWidth: true
                    color: deck.ink
                    font.family: deck.fontFamily; font.bold: true; font.pixelSize: 14
                }
                DeckNumber {
                    objectName: "number"
                    theme: deck; from: 1; to: 120; value: 12
                    Layout.preferredWidth: 64
                    Accessible.name: "Window in seconds"
                }
                DeckCombo {
                    objectName: "historyChoice"
                    theme: deck; arrowOnly: true; alignPopupRight: true
                    Layout.preferredWidth: 30
                    menuWidth: 325; wrapOptions: true
                    model: ["Short entry", "A deliberately long entry that wraps across multiple lines and keeps its full meaning without truncation", "An older entry"]
                    annotatedIndex: 2; annotation: "replaced next"
                    Accessible.name: "History"
                }
                DeckButton {
                    objectName: "settingsButton"
                    theme: deck; text: "settings"
                    onClicked: menu.popup(parent, x + width - menu.width, y + height + deck.popupGap)
                    Menu {
                        id: menu
                        objectName: "settingsMenu"
                        width: 200; padding: deck.menuPadding
                        background: DeckPopupPanel { theme: deck }
                        DeckMenuItem { theme: deck; text: "Appearance" }
                        DeckMenuItem { theme: deck; text: "Unavailable action"; enabled: false }
                    }
                }
            }
            Canvas {
                id: canvas
                Layout.fillWidth: true; Layout.fillHeight: true
                onPaint: {
                    const c = getContext("2d"); c.reset()
                    c.fillStyle = deck.signal
                    if (window.mode === 0) return
                    for (let x = 0; x < width; x += 4) {
                        const h = (0.15 + Math.abs(Math.sin(x * 0.037)) * 0.5) * height
                        c.fillRect(x, (height-h)/2, 2, h)
                    }
                }
                Connections { target: window; function onModeChanged() { canvas.requestPaint() } }
            }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 4
            DeckButton {
                objectName: "stateButton"
                theme: deck; text: ["empty", "active", "disabled"][window.mode]
                onClicked: window.mode = (window.mode + 1) % 3
            }
            DeckButton {
                id: run
                objectName: "runButton"
                theme: deck; text: "run"; checkable: true
                enabled: window.mode !== 2
            }
            Item { Layout.fillWidth: true }
            DeckButton { theme: deck; text: "save"; enabled: window.mode === 1 }
        }
    }
}
