import QtQuick
import QtQuick.Controls.Basic

Button {
    id: button
    property bool chosen: false
    property color ink: Theme.text
    property color highlightInk: Theme.light
    property int size: 15
    property string face: Theme.sans.name
    required property bool motion
    highlighted: hovered || visualFocus
    property real emphasis: enabled && visible && (highlighted || down) ? 1 : 0
    Amplification on emphasis { enabled: button.motion && button.visible && button.enabled }
    readonly property color resting: chosen ? Theme.selected : ink
    readonly property color tint: {
        if (!enabled) return Theme.quiet
        if (down) return Theme.accent
        const lit = Theme.mix(resting, highlightInk, emphasis)
        return Qt.rgba(lit.r, lit.g, lit.b, resting.a + (1-resting.a)*emphasis)
    }
    Accessible.description: chosen ? "selected" : ""
    hoverEnabled: true
    padding: 6
    // Keep the same target as weight and keyboard focus change.
    TextMetrics {
        id: measure
        text: button.text
        font.family: button.face
        font.weight: Font.ExtraBold
        font.letterSpacing: .138
        font.pixelSize: button.size
    }
    implicitWidth: Math.ceil(measure.advanceWidth)+20
    implicitHeight: Math.max(36, implicitContentHeight + 10)
    background: null
    contentItem: Text {
        text: button.text
        textFormat: Text.PlainText
        font.family: button.face
        color: button.visualFocus ? Theme.accent : button.tint
        font.pixelSize: button.size
        font.weight: button.visualFocus ? Font.ExtraBold : Math.round(button.chosen ? 700 + 100 * button.emphasis : 400 + 310 * button.emphasis)
        font.letterSpacing: .138 * button.emphasis
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideMiddle
    }
}
