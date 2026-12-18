import QtQuick
import QtQuick.Controls

SpinBox {
    id: control
    required property QtObject theme
    implicitWidth: 64
    implicitHeight: 32
    editable: true
    wheelEnabled: true
    font.family: theme.fontFamily
    font.weight: Font.Bold
    font.pixelSize: theme.numberFontSize
    contentItem: TextInput {
        text: control.displayText
        font: control.font
        color: control.enabled ? control.theme.ink : control.theme.disabled
        selectionColor: control.theme.accent
        selectedTextColor: control.theme.accentInk
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        padding: 6
        clip: true
        readOnly: !control.editable
        validator: control.validator
        inputMethodHints: control.inputMethodHints
    }
    background: Item {}
    up.indicator: Item { implicitWidth: 0; implicitHeight: 0 }
    down.indicator: Item { implicitWidth: 0; implicitHeight: 0 }
}
