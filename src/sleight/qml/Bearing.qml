import QtQuick

// The emitter has one solid silhouette in the field and both choice lists.
// The receiving point belongs to the scene or the moving menu selection.
Item {
    id: pair
    anchors.fill: parent
    required property real sourceX
    required property real sourceY
    required property real targetX
    required property real targetY
    property bool emitting: true
    property real emphasis: 0
    property real sizeFactor: 1
    property real foreshortening: 1
    // Recover the direction on the sheet before flattening the glyph.
    // Its tip still points along the projected source-listener line.
    readonly property real heading: angle+Math.PI/4
    readonly property real sheetAngle: Math.atan2(Math.sin(heading)/foreshortening,Math.cos(heading))
    // At rest the ray runs down the diagonal, with no source rotation.
    readonly property real vertex: 7.8
    readonly property real pivot: 4.4
    readonly property real unit: 2.4
    property color sourceInk: Theme.accent
    readonly property real separation: Math.hypot(targetX-sourceX,targetY-sourceY)
    property real coincidentAngle: 0
    readonly property real angle: (separation < .01 ? coincidentAngle :
                                   Math.atan2(targetY-sourceY,targetX-sourceX)) - Math.PI/4

    Canvas {
        visible: pair.emitting
        property real magnification: pair.sizeFactor * (1 + .30 * pair.emphasis)
        onMagnificationChanged: requestPaint()
        width: Math.ceil(24 * pair.sizeFactor); height: width
        x: pair.sourceX-width/2
        y: pair.sourceY-height/2
        property color ink: pair.sourceInk
        property real depth: pair.foreshortening
        onDepthChanged: requestPaint()
        property real turn: pair.sheetAngle-Math.PI/4
        onTurnChanged: requestPaint()
        onInkChanged: requestPaint()
        onPaint: {
            const c=getContext("2d")
            c.reset()
            c.translate(width/2,height/2)
            c.scale(1,depth)
            c.rotate(turn)
            c.scale(pair.unit*magnification,pair.unit*magnification)
            c.translate(-pair.pivot,-pair.pivot)
            c.beginPath()
            c.moveTo(1.8,1.8)
            c.lineTo(pair.vertex,3.5)
            c.lineTo(3.5,pair.vertex)
            c.closePath()
            c.fillStyle=ink
            c.fill()
        }
    }
}
