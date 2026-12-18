import QtQuick
import QtQuick.Controls

MenuItem {
    id: control
    required property QtObject theme
    height: visible ? theme.menuRowHeight : 0
    implicitHeight: visible ? theme.menuRowHeight : 0
    leftPadding: theme.menuTextPadding
    rightPadding: theme.menuTextPadding
    font.family: theme.fontFamily
    font.weight: Font.Bold
    font.pixelSize: theme.menuFontSize
    contentItem: Text {
        text: control.text
        font: control.font
        color: control.enabled ? theme.ink : theme.disabled
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: DeckMenuHighlight {
        theme: control.theme
        highlighted: control.enabled && (control.highlighted || control.hovered)
    }
}
