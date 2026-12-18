import QtQuick

Canvas {
    id: surface
    property color baseColor: "#111724"
    property color endColor: "#242f4a"
    property bool gradientOn: true
    property int surfaceStyle: 0 // 0: fractured enamel; 1: black lacquer
    property int surfaceStrength: 60
    property int seed: 47

    function hash(n) {
        const x = Math.sin(n * 127.1 + seed * 311.7) * 43758.5453
        return x - Math.floor(x)
    }
    function drawSurface(c, w, h, quiet) {
        c.save()
        const bg = c.createLinearGradient(0, 0, w, h * .35)
        bg.addColorStop(0, quiet ? Qt.darker(baseColor, 1.24) : baseColor)
        bg.addColorStop(1, quiet ? Qt.darker(gradientOn ? endColor : baseColor, 1.5)
                                 : (gradientOn ? endColor : baseColor))
        c.fillStyle = bg
        c.fillRect(0, 0, w, h)
        if (!quiet) {
            const strength = Math.max(0, Math.min(1, surfaceStrength / 100))
            if (surfaceStyle === 0) {
                // Large seeded planes; colors derive from the chosen palette.
                const xs = [0.08 + hash(1)*.16, .43 + hash(2)*.14, .73 + hash(3)*.16]
                for (let i = 0; i < 3; ++i) {
                    const x = xs[i] * w
                    const spread = (.10 + hash(i + 10)*.09) * w
                    const lean = (.07 + hash(i + 20)*.12) * w
                    c.beginPath()
                    c.moveTo(x, 0); c.lineTo(x + spread, 0)
                    c.lineTo(x + spread - lean, h); c.lineTo(x - lean, h); c.closePath()
                    const g = c.createLinearGradient(x - lean, h, x + spread, 0)
                    g.addColorStop(0, Qt.rgba(endColor.r, endColor.g, endColor.b, 0))
                    g.addColorStop(.58, Qt.rgba(endColor.r, endColor.g, endColor.b, .20 * strength))
                    g.addColorStop(1, Qt.rgba(0.75, 0.82, 0.94, .13 * strength))
                    c.fillStyle = g; c.fill()
                }
            } else {
                // A single broad reflection, not an additional texture layer.
                const sheen = c.createLinearGradient(0, 0, 0, h)
                sheen.addColorStop(0, Qt.rgba(.75, .80, .90, .13 * strength))
                sheen.addColorStop(.28, Qt.rgba(.55, .60, .75, .035 * strength))
                sheen.addColorStop(.6, Qt.rgba(.55, .60, .75, 0))
                sheen.addColorStop(1, Qt.rgba(0, 0, 0, .13 * strength))
                c.fillStyle = sheen; c.fillRect(0, 0, w, h)
            }
        }
        c.restore()
    }
    onPaint: { const c = getContext("2d"); c.reset(); drawSurface(c, width, height, false) }
    onBaseColorChanged: requestPaint()
    onEndColorChanged: requestPaint()
    onGradientOnChanged: requestPaint()
    onSurfaceStyleChanged: requestPaint()
    onSurfaceStrengthChanged: requestPaint()
    onSeedChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
}
