import QtQuick

// Leave the words and their hit areas still. Aim at the current position of
// the moving square, including partway through a reversal.
Bearing {
    id: aim
    required property bool motion
    required property real destination
    sourceX: 12
    sourceY: height/2
    sourceInk: Theme.selected
    property alias duration: travel.duration
    property bool sliderThumb: false
    property real pressure: 0
    property Item subject
    property Item previous
    property point goal: Qt.point(width-9, destination)
    property point position: goal
    // A sheet can retract the current position towards its button while
    // preserving the interrupted journey between choices.
    property point projected: position
    readonly property real focusX: projected.x
    readonly property real focusY: projected.y
    property color focusInk: Theme.accent
    readonly property int halfSize: 3
    targetX: receiver.x
    targetY: receiver.y
    Rectangle {
        id: receiver
        scale: 1 + .32 * aim.pressure
        antialiasing: aim.sliderThumb || travel.running
        x: (antialiasing ? aim.focusX : Math.round(aim.focusX))-aim.halfSize
        y: (antialiasing ? aim.focusY : Math.round(aim.focusY))-aim.halfSize
        width: 2*aim.halfSize; height: width
        color: aim.focusInk
    }
    FocusGlide {
        id: travel
        target: aim
        property: "position"
    }
    function hold() { travel.stop() }
    function follow(animate) {
        travel.stop()
        if (animate) {
            travel.to = goal
            travel.start()
        } else position = goal
    }
    property bool ready: false
    Component.onCompleted: { follow(false); ready = true }
    onGoalChanged: if (ready) {
        follow(motion && (!subject || previous !== subject))
        previous = subject
    }
    onMotionChanged: if (!motion && ready) follow(false)

    function inkAt(center, extent) {
        const near=Math.exp(-Math.abs(center-destination)/extent)
        const passing=Math.exp(-Math.abs(center-focusY)/extent)
        return Qt.rgba(Theme.text.r,Theme.text.g,Theme.text.b,.64+.15*near+.21*passing)
    }
}
