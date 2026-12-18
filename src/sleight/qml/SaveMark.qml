import QtQuick

// vinylseek's record_deck.save_icon and pending_opacity (ca4d3a9).
// Keep the pulse phase at commitment as the same corners draw the check.
Canvas {
    id: mark
    objectName: "saveMark"
    required property color ink
    required property bool motion
    readonly property bool animate: visible && motion
    // The ellipsis takes all three fills only while it owns focus.
    property bool filled: false
    onFilledChanged: requestPaint()
    property bool audio: true
    property bool pending: soundmap.canSave || soundmap.saving
    function confirm() {
        if (animate && saved) join.restart()
    }
    property bool saved: soundmap.audioSaved
    property int phase: -1
    property real travel: 0
    readonly property real done: !saved ? 0 : join.running ? travel : 1

    Timer {
        interval: 100
        repeat: true
        running: mark.animate && !mark.saved && mark.pending
        onTriggered: mark.phase = (mark.phase+1)%12
    }
    NumberAnimation {
        id: join
        target: mark
        property: "travel"
        from: 0
        to: 1
        duration: 240
        easing.type: Easing.OutCubic
    }
    // Restoring the last written mix by undoing an edit is not another save.
    Connections {
        target: soundmap
        function onAudioSaveConfirmed() {
            if (mark.audio) mark.confirm()
        }
    }
    onSavedChanged: if (!saved) { join.stop(); phase = -1 }
    onAnimateChanged: if (!animate) { join.stop(); phase = -1 }
    onPhaseChanged: requestPaint()
    onDoneChanged: requestPaint()
    onInkChanged: requestPaint()
    onPaint: {
        const c = getContext("2d")
        c.reset()
        c.translate(Math.round((width-24)/2), Math.round((height-24)/2))
        c.fillStyle = ink
        const outer = [1,12], inner = [4.2,8.8], elbow = [9.3,14]
        const top = [21,3], tip = [23,5], heel = [9.3,20.5]
        function polygon(points) {
            c.beginPath()
            c.moveTo(points[0][0], points[0][1])
            for (let j=1; j<points.length; j++) c.lineTo(points[j][0], points[j][1])
            c.closePath()
            if (filled || saved) c.fill()
            else {
                c.strokeStyle=ink
                c.stroke()
            }
        }
        if (done >= 1) {
            // One silhouette at rest keeps seams out of the long arm.
            polygon([outer,inner,elbow,top,tip,heel])
            return
        }
        function mix(a,b,t) {
            return [a[0]+(b[0]-a[0])*t, a[1]+(b[1]-a[1])*t]
        }
        const cuts = [[inner,outer], [elbow,heel],
                      [mix(elbow,top,.5),mix(heel,tip,.5)], [top,tip]]
        for (let i=0; i<3; i++) {
            const x = 4+8*i
            const t = Math.max(0,Math.min(1,(done-.09*i)/.82))
            const pulse = phase < 0 ? .78 : .62+.38*Math.sin(phase*Math.PI/6-x*Math.PI/12)
            c.globalAlpha = pulse+(1-pulse)*t
            if (!filled && !saved && t===0) {
                c.strokeStyle=ink
                c.strokeRect(x-2.5,9.5,5,5)
                continue
            }
            polygon([mix([x-3,9],cuts[i][0],t), mix([x+3,9],cuts[i+1][0],t),
                     mix([x+3,15],cuts[i+1][1],t), mix([x-3,15],cuts[i][1],t)])
        }
    }
}
