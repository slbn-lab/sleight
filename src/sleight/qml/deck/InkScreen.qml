import QtQuick

// Drawn in ink: the one dot screen of the command kit's theme-park.css, fixed over the whole window
// (4.243px lattice turned 45 degrees, dots of .85px). The web draws it with mix-blend-mode: difference at
// rgb(41,41,41); Qt Quick has no blend over what lies beneath, so the dots are the ink at the same strength,
// which matches it over every dark ground the deck uses. Place one over the window's content.
Canvas {
    id: screen
    required property QtObject theme
    visible: theme.inkOn
    enabled: false
    z: 1000
    renderStrategy: Canvas.Cooperative
    onPaint: {
        const c = getContext("2d"); c.reset()
        if (!visible) return
        const step = 4.243, half = step / 2, r = 0.85
        c.fillStyle = Qt.rgba(theme.ink.r, theme.ink.g, theme.ink.b, 41 / 255)
        c.beginPath()
        for (let y = 0, row = 0; y < height + step; y += half, ++row) {
            for (let x = row % 2 ? half : 0; x < width + step; x += step) {
                c.moveTo(x + r, y); c.arc(x, y, r, 0, Math.PI * 2)
            }
        }
        c.fill()
    }
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onVisibleChanged: requestPaint()
    Connections { target: screen.theme; function onInkChanged() { screen.requestPaint() } }
}
