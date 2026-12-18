import QtQuick
import QtQuick.Controls

Button {
    id: control
    required property QtObject theme
    property bool switchedOn: checked
    property bool danger: false
    implicitHeight: theme.commandHeight
    leftPadding: 9
    rightPadding: 9
    font.family: theme.fontFamily
    font.pixelSize: theme.commandFontSize
    font.weight: Font.Bold
    contentItem: FreneticText {
        text: control.text
        font: control.font
        color: !control.enabled ? theme.disabled : control.danger ? theme.record : control.hovered ? theme.accent : theme.ink
        accent: !control.enabled ? theme.disabled : control.danger ? theme.record : theme.accent
        switchedOn: control.switchedOn
        motion: theme.animateText && control.enabled
        strength: theme.textDistortion
        seed: theme.seed
        phase: theme.phase
    }
    Accessible.name: text
    background: Item {
        implicitWidth: 0
        implicitHeight: 0
        // Keyboard focus is an underline, leaving every button borderless.
        Rectangle {
            visible: control.visualFocus
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: 24
            height: 1
            color: control.theme.ink
        }
    }
}
