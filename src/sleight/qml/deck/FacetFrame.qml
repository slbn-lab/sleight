import QtQuick

Canvas {
    id: frame
    property color fillColor: "transparent"
    property color lineColor: "#7d93b5"
    property real cut: 8
    property bool pointed: false
    property real lineWidth: 1
    property bool edgeLight: false
    onFillColorChanged: requestPaint()
    onLineColorChanged: requestPaint()
    onCutChanged: requestPaint()
    onPointedChanged: requestPaint()
    onLineWidthChanged: requestPaint()
    onEdgeLightChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        const c = getContext("2d"); c.reset()
        const p = lineWidth / 2, w = width-p, h = height-p
        const k = Math.min(cut, height/3, width/4)
        c.beginPath(); c.moveTo(p+k,p); c.lineTo(w-k,p)
        if(pointed) { c.lineTo(w,height/2); c.lineTo(w-k,h) }
        else { c.lineTo(w,p+k); c.lineTo(w,h) }
        c.lineTo(p,h); c.lineTo(p,p+k); c.closePath()
        c.fillStyle=fillColor; c.fill()
        c.strokeStyle=lineColor; c.lineWidth=lineWidth; c.stroke()
        if (edgeLight) {
            const glint = c.createLinearGradient(p, 0, Math.min(w, p + width*.28), 0)
            glint.addColorStop(0, Qt.rgba(.78,.84,.95,.48))
            glint.addColorStop(1, Qt.rgba(.78,.84,.95,0))
            c.strokeStyle=glint; c.lineWidth=1
            c.beginPath(); c.moveTo(p,p+k); c.lineTo(p+k,p); c.lineTo(Math.min(w,p+width*.28),p); c.stroke()
        }
    }
}
