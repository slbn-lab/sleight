import QtQuick
import "Pencil.js" as Pencil

Item {
    id: wings
    objectName: "stereoWings"
    required property Item map
    required property real opening
    readonly property real reach: width*(.29+.085*soundmap.breadth+.052*soundmap.matrix[0])
    readonly property real extent: height*(.215+.05*soundmap.room)
    readonly property bool playing: (!map.spatial || map.unified) && (soundmap.liveOn || soundmap.playing) &&
                                    Window.visibility!==Window.Minimized
    property real light: map.wingPointed || map.contact==="wing" ? 1 : 0
    Behavior on light { enabled: wings.map.motion; NumberAnimation { duration: 150 } }
    visible: opening>0
    opacity: opening
    scale: .75+.25*opening
    // The inner seam stays fixed. Each blank has its own outer cut.
    function tip(sign) {
        switch (Theme.shape) {
        case "sleeve": return [.98,-.73]
        case "crossing": return [.96,-.91]
        case "pinwheel": return [1,sign<0 ? -.62 : -1.14]
        default: return [1,-1]
        }
    }
    function atEdge(x,y) {
        const dx=x-width/2, cut=tip(Math.sign(dx))
        return Math.abs(dx)>reach*.70 && Math.abs(dx)<reach+16 &&
                y>height/2+extent*cut[1]-16 && y<height/2+extent*.48
    }
    Canvas {
        anchors.fill: parent
        readonly property var pose: [wings.reach,wings.extent,Theme.shape,Theme.name,Theme.texture,
                                      Theme.finish,wings.light,map.wallLight,map.material]
        onPoseChanged: if (visible) requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        onPaint: {
            const c=getContext("2d")
            c.reset()
            c.translate(width/2,height/2)
            for (const sign of [-1,1]) {
                c.save()
                c.scale(sign,1)
                const r=wings.reach,h=wings.extent
                const cut=wings.tip(sign)
                const top=[r*cut[0],h*cut[1]], hinge=[0,-.45*h], foot=[0,.77*h]
                const fold=[r*.82,-.57*h], elbow=[r*.93,h*.04]
                const lower=Theme.shape==="pinwheel" ? [r*.95,h*(sign<0 ? 1.08 : .54)] :
                            Theme.shape==="sleeve" ? [r*.97,h*.7] : [r*.77,h*.65]
                const tail=Theme.shape==="crossing" ? [r*.34,h*1.12] : [r*.48,h]
                function plane(ink,points) {
                    c.beginPath()
                    Pencil.trace(c,points)
                    c.fillStyle=ink
                    c.fill()
                    if (Theme.pencil) {
                        c.strokeStyle=Theme.graphite
                        c.lineWidth=Theme.finish==="hairline" ? .65 : 1.1
                        c.stroke()
                        if (Theme.finish==="retraced") Pencil.retrace(c,points,.7)
                    }
                }
                const stock=Theme.pencil ? Theme.floorInk : Theme.stock
                const shade=v=>Theme.mix(stock,Theme.fold,v)
                plane(stock,[hinge,top,elbow,lower,foot])
                plane(shade(.24),[hinge,top,fold])
                plane(shade(.53),[fold,elbow,lower])
                plane(shade(.1),[foot,fold,lower])
                plane(shade(.3),[foot,lower,tail])
                plane(shade(.6),[tail,[r*.4,h*.65],foot])
                plane(shade(.09),[hinge,fold,[0,h*.3]])
                plane(shade(.31),[hinge,[r*.46,-h*.51],[0,-h*.12]])
                plane(Theme.mix(stock,Theme.page,.24),[[0,h*.3],[r*.47,-h*.19],foot])
                const edge=[top,fold,elbow]
                plane(Theme.mix(Theme.fold,Theme.accent,.58*wings.light+.22*map.wallLight),edge)
                if (Theme.texture!=="stock")
                    Pencil.texture(c,edge,map.material,Theme,Math.max(.4,r/250),.64)
                if (Theme.shape==="crossing") plane(shade(.68),[lower,elbow,[r,.31*h]])
                if (Theme.shape==="sleeve") plane(shade(.48),[top,lower,elbow])
                c.restore()
            }
        }
    }

    // The existing meter supplies combined RMS, normalized power imbalance
    // and the side fraction of total power. Recover each channel's RMS.
    property real leftLevel: 0
    property real rightLevel: 0
    // Meter balance is (R²-L²)/sum, side is (sum-2LR)/(2sum).
    // A silent channel has no defined correlation.
    property string correlation: "—"
    property real separation: 0
    property real phase: 0
    function clear() {
        correlation="—"
        leftLevel=rightLevel=separation=phase=0
        if (wings.visible) lines.requestPaint()
    }
    onPlayingChanged: clear()
    Connections {
        target: soundmap
        enabled: wings.playing
        function onWaveFrame(frame) {
            if (frame.length<6) return
            const balance=Number(frame[4])
            wings.leftLevel=frame[3]*Math.sqrt(Math.max(0,1-balance))
            wings.rightLevel=frame[3]*Math.sqrt(Math.max(0,1+balance))
            const side=Math.max(0,Math.min(1,Number(frame[5])))
            const denominator=Math.sqrt(Math.max(0,1-balance*balance))
            if (Math.min(wings.leftLevel,wings.rightLevel)<.0001 || denominator<1e-6) wings.correlation="—"
            else {
                const value=Math.max(-1,Math.min(1,(1-2*side)/denominator))
                wings.correlation=(value<-.005 ? "−" : "+")+Math.abs(value).toFixed(2)
            }
            wings.separation=Math.sqrt(side)/(Math.sqrt(side)+Math.sqrt(1-side))
            if (wings.visible) {
                if (map.waveMotion && frame[3]>.0001) wings.phase=(wings.phase+.086)%(2*Math.PI)
                lines.requestPaint()
            }
        }

    }
    Canvas {
        id: lines
        anchors.fill: parent
        readonly property var pose: [wings.reach,wings.extent,Theme.name,Theme.finish,map.waveMotion,soundmap.mono]
        onPoseChanged: requestPaint()
        onPaint: {
            const c=getContext("2d")
            c.reset()
            c.translate(width/2,height/2)
            const h=wings.extent, spread=soundmap.mono ? 0 : wings.separation
            for (const sign of [-1,1]) {
                const rms=sign<0 ? wings.leftLevel : wings.rightLevel
                if (rms<.0001) continue
                const level=Math.min(1,Math.pow(rms,.55)*2.7)
                c.save()
                c.scale(sign,1)
                for (let j=-2;j<=2;j++) {
                    const points=[],bottom=[]
                    for (let i=0;i<=56;i++) {
                        const u=i/56, envelope=Math.sin(Math.PI*u)
                        const x=wings.reach*.86*u
                        const y=h*(.15-.45*u+envelope*(j*(.02+.18*spread)+.13*Math.sin(Math.PI*(2.3*u-.25))+
                            level*.29*Math.sin(7.6*u-(map.waveMotion ? wings.phase : 0)+j*.47)))
                        const d=(.35+level*(j===0 ? 1.75 : .96))*Math.pow(envelope,.64)
                        points.push([x,y-d])
                        bottom.push([x,y+d])
                    }
                    c.beginPath()
                    Pencil.trace(c,points.concat(bottom.reverse()))
                    c.fillStyle=Theme.pencil ? (j ? Theme.graphite : Theme.direct) :
                                Theme.mix(Theme.accent,j ? Theme.displayInk : Theme.light,j ? .83 : .35)
                    c.globalAlpha=Math.min(1,.24+level*.85-.04*Math.abs(j))
                    c.fill()
                }
                c.restore()
            }
        }
    }
}
