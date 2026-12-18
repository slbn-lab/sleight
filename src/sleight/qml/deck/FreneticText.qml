import QtQuick

// TWTNW Frenetic Scanline cadence, adapted to glyph slices rather than a fill.
Item {
    id: root
    property alias text: label.text
    property alias font: label.font
    property color color: "#e6ecf4"
    property color accent: "#7d93b5"
    property bool switchedOn: false
    property bool motion: true
    property real strength: 1.0
    property int seed: 47
    property int phase: 0
    readonly property int frame: motion ? phase : 0
    readonly property int textSeed: {
        let n = seed
        for (let i = 0; i < text.length; ++i) n = (n * 31 + text.charCodeAt(i)) % 65521
        return n
    }
    implicitWidth: label.implicitWidth + 8
    implicitHeight: label.implicitHeight
    function noise(i, salt) {
        const n = Math.sin((i + 1) * 12.9898 + (frame + textSeed) * 78.233 + salt) * 43758.5453
        return n - Math.floor(n)
    }
    Item {
        id: glyphs
        anchors.centerIn: parent
        width: label.implicitWidth + 8
        height: label.implicitHeight
        Text {
            id: label
            x: 4
            color: root.color
            opacity: root.switchedOn ? 0.55 : 1
            font.family: "Pretendard"
            font.pixelSize: 13
            font.weight: Font.Bold
        }
        Repeater {
            model: root.switchedOn ? Math.ceil(glyphs.height / 2) : 0
            Item {
                required property int index
                y: index * 2
                width: glyphs.width
                height: Math.min(2, glyphs.height - y)
                clip: true
                readonly property real shift: (root.noise(index, 3) - 0.5) * 4 * root.strength
                Text {
                    x: 4 + parent.shift
                    y: -parent.y
                    text: root.text
                    font: label.font
                    color: Qt.tint(root.color, Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.32 + root.noise(parent.index, 19) * 0.35))
                    opacity: 0.85 + root.noise(parent.index, 41) * 0.15
                }
            }
        }
        Repeater {
            model: root.switchedOn ? 3 : 0
            Item {
                required property int index
                y: Math.floor(root.noise(index, 71) * Math.max(1, glyphs.height - 1))
                width: glyphs.width
                height: 1
                clip: true
                Text {
                    x: 4 + (root.noise(parent.index, 83) - 0.5) * 9 * root.strength
                    y: -parent.y
                    text: root.text
                    font: label.font
                    color: root.accent
                    opacity: 0.34
                }
            }
        }
    }
}
