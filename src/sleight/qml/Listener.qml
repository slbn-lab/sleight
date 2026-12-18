import QtQuick

// The moon opens toward the front and leaves the centre clear for the source.
Canvas {
    width: 100
    height: 90
    property real emphasis: 0
    // Keep the opening legible even when the paper is nearly edge-on.
    property real foreshortening: 1
    property real heading: 0
    readonly property real across: Math.hypot(Math.cos(heading), foreshortening*Math.sin(heading))
    readonly property real depth: Math.hypot(Math.sin(heading), foreshortening*Math.cos(heading))
    onAcrossChanged: requestPaint()
    onDepthChanged: requestPaint()
    readonly property color ink: Theme.pencil ? Theme.mix(Theme.graphite, Theme.direct, emphasis)
                                              : Theme.mix(Theme.text, Theme.accent, emphasis)
    // Luminance cutout from 20261213_190748.jpg, rotated to face front.
    readonly property url moon: Qt.resolvedUrl("listener-moon.png")
    scale: Theme.pencil ? .62 + .10 * emphasis : 1.15 * (.40 + .07 * emphasis)

    Component.onCompleted: loadImage(moon)
    onImageLoaded: requestPaint()
    onInkChanged: requestPaint()
    onPaint: {
        const context = getContext("2d")
        context.reset()
        if (!isImageLoaded(moon))
            return
        // Compress the original cutout about the acoustic origin, then let
        // the item rotate its opening toward the projected front.
        context.translate(width/2,height/2)
        context.scale(across,depth)
        context.translate(-width/2,-height/2)
        context.drawImage(moon, 0, 0, width, height)
        context.globalCompositeOperation = "source-in"
        context.fillStyle = ink
        context.fillRect(0, 0, width, height)
    }
}
