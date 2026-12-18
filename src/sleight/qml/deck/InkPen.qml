import QtQuick

// Drawn in ink: the pen line the command kit draws around a panel when a theme is on (theme-park.css,
// #ink-pen): about 3px, swelling, thinning and breaking along its length. The web makes it with an SVG
// noise filter; here the same character comes from seeded smooth noise walked around the edge. `mark`
// picks one of the kit's pen variations, so neighbouring panels do not break in the same places.
Canvas {
    id: pen
    property color lineColor: "white"
    property int mark: 0
    property real weight: 3
    enabled: false
    renderStrategy: Canvas.Cooperative

    function hash(n) {
        const x = Math.sin(n * 127.1 + (mark + 1) * 311.7) * 43758.5453
        return x - Math.floor(x)
    }
    // Smooth noise along the perimeter: knots every `span` pixels, eased between.
    function noise(t, span, salt) {
        const i = Math.floor(t / span), f = t / span - i, e = f * f * (3 - 2 * f)
        return hash(i + salt) * (1 - e) + hash(i + 1 + salt) * e
    }
    onPaint: {
        const c = getContext("2d"); c.reset()
        const inset = weight, w = width - inset * 2, h = height - inset * 2
        if (w <= 0 || h <= 0) return
        const corners = [[inset, inset], [inset + w, inset], [inset + w, inset + h], [inset, inset + h], [inset, inset]]
        c.strokeStyle = lineColor
        c.lineCap = "round"
        let travelled = 0
        for (let side = 0; side < 4; ++side) {
            const [x0, y0] = corners[side], [x1, y1] = corners[side + 1]
            const length = Math.hypot(x1 - x0, y1 - y0)
            for (let s = 0; s < length; s += 2.5) {
                const t = travelled + s
                // Breaks: where the slow noise dips, the pen lifts.
                if (noise(t, 37, 400) < 0.13) continue
                const swell = 0.35 + 1.05 * noise(t, 23, 0) + 0.25 * noise(t, 7, 900)
                const a = s / length, b = Math.min(1, (s + 2.5) / length)
                c.lineWidth = Math.max(0.6, weight * swell)
                c.beginPath()
                c.moveTo(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a)
                c.lineTo(x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)
                c.stroke()
            }
            travelled += length
        }
    }
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onLineColorChanged: requestPaint()
    onMarkChanged: requestPaint()
    onVisibleChanged: if (visible) requestPaint()
}
