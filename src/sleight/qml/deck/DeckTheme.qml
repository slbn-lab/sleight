import QtQuick

QtObject {
    id: theme
    readonly property string appearanceName: typeof themeParkCandidate !== "undefined" ? themeParkCandidate : ""
    readonly property var appearancePalette: {
        switch (appearanceName) {
        case "nightfall": return ["#18202d", "#d9e3f1", "#6e829c"]
        case "impact": return ["#000000", "#ffffff", "#aaaaaa"]
        case "redline": return ["#2c1a23", "#efdde4", "#9a7686"]
        default: return null
        }
    }
    readonly property bool appearanceActive: appearancePalette !== null
    // Drawn in ink (command kit 2, KAN-DEC-060): the launcher's COMMAND_INK=1, given to QML as commandInk.
    // On the command's own look only InkScreen's dots apply; with an appearance, panels get InkPen's frame.
    readonly property bool inkOn: typeof commandInk !== "undefined" && commandInk === true
    readonly property color appearanceInk: appearanceActive ? appearancePalette[1] : customInk
    objectName: "deckTheme"
    property bool animateText: true
    property bool motionAllowed: true
    property bool hasActiveText: false
    property real textDistortion: 1
    property int seed: 47
    property int phase: 0
    property Timer clock: Timer {
        running: theme.animateText && theme.motionAllowed && theme.hasActiveText
        repeat: true
        // Same noise(5, 41) cadence as TWTNW's StreakHighlight.qml.
        interval: 75 + Math.floor((Math.sin(6 * 12.9898 + (theme.phase + theme.seed) * 78.233 + 41) * 43758.5453 % 1 + 1) % 1 * 110)
        onTriggered: theme.phase=(theme.phase+1)%8192
    }
    readonly property string kitVersion: "1.0.0+appearance.2"
    property color customShell: "#111724"
    property color customInk: "#e6ecf4"
    property color customRule: "#53647b"
    readonly property int commandFontSize: 16
    readonly property int menuFontSize: 14
    readonly property int numberFontSize: 13
    readonly property int commandHeight: 29
    readonly property int menuRowHeight: 34
    readonly property int menuPadding: 4
    readonly property int menuTextPadding: 12
    readonly property int menuVerticalPadding: 8
    readonly property int menuSelectionPadding: 22
    readonly property int popupGap: 4
    readonly property int popupMaxHeight: 200
    readonly property int ribbonInset: 8
    readonly property int ribbonSpacing: 3
    readonly property color shell: appearanceActive ? appearancePalette[0] : customShell
    readonly property color raised: Qt.lighter(shell, 1.3)
    readonly property color well: Qt.darker(shell, 1.3)
    readonly property color rule: appearanceActive ? appearancePalette[2] : customRule
    readonly property color ink: appearanceInk
    readonly property color muted: Qt.tint(ink, Qt.rgba(shell.r, shell.g, shell.b, 0.25))
    readonly property color disabled: Qt.tint(ink, Qt.rgba(shell.r, shell.g, shell.b, 0.57))
    property color accent: appearanceActive ? appearanceInk : "#7d93b5"
    readonly property color accentInk: appearanceActive ? shell : "#101726"
    readonly property color signal: Qt.darker(accent, 1.25)
    readonly property color selection: Qt.tint(shell, Qt.rgba(accent.r, accent.g, accent.b, 0.16))
    readonly property color playhead: appearanceActive ? ink : "#ffdee7"
    readonly property color menuHighlight: Qt.tint(raised, Qt.rgba(ink.r, ink.g, ink.b, 0.12))
    readonly property color hover: Qt.tint(shell, Qt.rgba(accent.r, accent.g, accent.b, 0.10))
    readonly property color record: appearanceActive ? ink : "#ff8895"
    readonly property color gap: appearanceActive ? ink : "#ffb384"
    property string fontFamily: "Pretendard"
    property real signalGain: 0.44
}
