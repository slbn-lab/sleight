import QtQuick
import "Pencil.js" as Pencil

Canvas {
    id: waves
    renderStrategy: Canvas.Threaded
    objectName: "wavefronts"
    required property var controller
    required property Item map
    required property bool motion
    readonly property point origin: Qt.point(map.sx,map.sy)
    property var projection: [map.layers, origin, map.spatial, map.yaw, map.pitch, map.depth, Theme.name, Theme.finish]
    onProjectionChanged: if (!map.gliding || map.adjusting || !motion) requestPaint()
    property var history: []
    property bool silent: true
    readonly property int lifetime: 1100
    visible: map.spatial && (controller.liveOn || controller.playing) && Window.visibility!==Window.Minimized
    function resetInk() {
        history = []
        silent = true
        requestPaint()
    }
    readonly property bool reflecting: !controller.bypassed && controller.reflectionsOn && map.six &&
                                       (map.unified ? controller.room>0 :
                                        (!map.combined || controller.placementOn) &&
                                        (controller.microRoom || (controller.room>0 && controller.breadth>0)))
    onReflectingChanged: resetInk()
    readonly property var transport: [controller.liveOn,controller.sourceName,controller.wholeSong,controller.start]
    // Compare values, not array identity on a general controller update.
    readonly property string transportKey: JSON.stringify(transport)
    onTransportKeyChanged: resetInk()
    onVisibleChanged: resetInk()
    onMotionChanged: resetInk()

    // One pair per meter window. A change of level loads the brush, and
    // a steady note leaves finer strands. A silent channel leaves none.
    function reading(frame, offset, prior) {
        const rms=frame[offset]
        if (rms<.0001) return null
        const level=Math.max(0,Math.min(1,(20*Math.log10(rms)+65)/60))
        const rise=motion ? level*Math.max(0,1-(prior ? prior.rms : 0)/rms) : 0
        // Compress each band independently so a quiet hat survives a kick.
        const base=frame.length===12 || frame.length===30 ? frame.length-6+offset : -1
        function band(i) {
            return base<0 ? 0 : Math.min(1,Math.log1p(80*frame[base+i])/3)
        }
        const mix=motion && prior ? .38 : 1
        function follow(i,key) {
            const value=band(i)
            return mix===1 ? value : value+(1-mix)*(prior[key]-value)
        }
        return {
            bass:follow(0,"bass"), middle:follow(1,"middle"), high:follow(2,"high"),
            rms:rms, weight:level*level, rise:rise,
            pressure:.38+level*level*1.4+rise*7+(motion ? 0 : 3*level),
            opacity:Math.min(1,.055+.29*level*level+.86*rise+(motion ? 0 : .56*level)),
            shift:.4*frame[offset+1], spread:1+.58*frame[offset+2]
        }
    }
    // Carry the gesture with its note. These are drawing cues, separate
    // from the measured level, balance, side energy and path timings.
    function articulation(mark) {
        const wet=mark.output, dry=mark.input
        const active=map.unified && !controller.bypassed
        const width=active && !controller.mono ? controller.matrix[0] : 0
        const sides=Math.min(1,width)
        const widen=controller.wideningOn && controller.binaural && !controller.classic ?
                    controller.stereoWidth*sides : 0
        // Widening before placement opens on the way out. After placement
        // the same turn is carried by the returning stroke.
        // At zero placement only a remaining room path separates the stages.
        const route=map.depth+(1-map.depth)*(mark.rays.length ? controller.room : 0)
        mark.order=(2*controller.widthOrder-1)*widen*route
        mark.fan=controller.breadth*sides
        mark.focus=active ? (controller.focus-.5)*map.depth : 0
        mark.stretch=active ? .32*(width-1)+.38*widen : 0
        // Relative spectral motion lets the heavy line briefly lead or
        // lag the fine one. Identical signals always recover the same turn.
        mark.turnOffset=active && wet && dry ?
            1.3*(wet.middle-dry.middle)+.8*(wet.high-dry.high)+.6*(wet.bass-dry.bass) : 0
    }
    function receive(frame) {
        if (!visible || ![6,12,24,30].includes(frame.length)) return
        if (Math.max(frame[0],frame[3])<.0001) {
            silent=true
            if (!motion) resetInk()
            return
        }
        const now=Date.now()
        const last=history[history.length-1]
        const prior=silent ? null : last
        const mark={born:now, onset:silent, rays:reflecting && frame.length>=24 ? frame.slice(6,24) : [], input:reading(frame,0,prior?.input), output:reading(frame,3,prior?.output)}
        articulation(mark)
        // Fit the longest path in the ink lifetime. Keep one slowdown
        // per wave so all six contacts retain their relative timing.
        let longest=0
        for (let i=0;i<mark.rays.length;i+=3) longest=Math.max(longest,mark.rays[i])
        mark.clock=longest ? Math.min(14000,lifetime/longest) : 14000
        mark.arrival=mark.clock*longest
        // Carry a short attack across the gap between successive lines.
        for (const key of ["input","output"]) {
            const ink=mark[key]
            if (!ink) continue
            const previous=prior?.[key+"Load"] ?? 0
            mark[key+"Load"]=Math.max(ink.rise,previous ? previous*Math.exp(-(now-prior.born)/85) : 0)
        }
        // Keep one underlying beat for both buses. Attacks accelerate the
        // brush, sustained mids carry it and silence lets the trail run out.
        const lead=mark.input || mark.output
        mark.turn=motion && last ? last.turn+Math.min(100,now-last.born)*last.speed : 0
        // Let the reflections carry the colour of the incoming note.
        if (mark.rays.length && mark.input)
            mark.tint=tone(mark.input.bass,mark.input.middle,mark.input.high)
        mark.speed=motion ? .006*lead.middle+.003*lead.bass+.011*lead.rise : 0
        silent=false
        // Bound bursts of queued worker messages even between repaints.
        history=motion ? history.slice(-31).concat([mark]) : [mark]
        if (!motion || !last) requestPaint()
    }
    Connections {
        target: waves.controller
        function onWaveFrame(frame) { waves.receive(frame) }
    }
    // Limit autonomous repaints. Camera and source changes still paint immediately.
    Timer {
        interval: 32
        repeat: true
        running: waves.motion && waves.visible && waves.history.length>0
        onTriggered: {
            const cutoff=Date.now()-waves.lifetime
            if (waves.history.length && waves.history[0].born<=cutoff)
                waves.history=waves.history.filter(item => item.born>cutoff)
            waves.requestPaint()
        }
    }

    // Keep the grain on the bristles as they travel. Precompute the nib
    // once to keep trigonometry out of the point loop.
    readonly property var nib: {
        const points=[]
        for (let j=0;j<=48;++j) {
            const a=j/48*2*Math.PI
            points.push({x:Math.sin(a), y:-Math.cos(a),
                         x2:Math.cos(2*a), y2:Math.sin(2*a),
                         x3:Math.cos(3*a), y3:Math.sin(3*a),
                         x5:Math.cos(5*a), y5:Math.sin(5*a),
                         load:.66+.34*Math.sin(5*a)+.26*Pencil.grain(41*j/48)})
        }
        return points
    }
    readonly property color inputInk: controller.recording
        ? (Theme.pencil ? Theme.mix(Theme.direct,"#d63732",.78) : Theme.recordLight)
        : Theme.pencil ? Theme.direct : Theme.reflected
    readonly property color outputInk: controller.recording
        ? (Theme.pencil ? Theme.mix(Theme.graphite,"#ad101b",.84) : Theme.recordWarm)
        : Theme.pencil ? Theme.mix(Theme.direct,Theme.graphite,.69) : Theme.direct
    onInputInkChanged: requestPaint()
    onOutputInkChanged: requestPaint()

    readonly property real bearing: map.spatial ? map.az-map.yaw*map.rad : Math.atan2(.86*controller.position,.48)
    readonly property real aimX: -Math.sin(bearing)
    readonly property real aimY: Math.cos(bearing)

    // One unit is 1/250 of the map radius. The direct stroke fades
    // locally while the six return paths keep their full clock.
    readonly property real fadeStart: .34
    readonly property real fadeEnd: .66
    function radiusAt(signal, age) { return 15+age*120+signal.weight*8 }
    function opacityAt(signal, output, age) {
        return (1-ease((age-fadeStart)/(fadeEnd-fadeStart)))*signal.opacity*(output ? 1 : .77)
    }

    // Pick out two short, tapered portions of the expanding wave above
    // and below the source. Both disappear into the main stroke overhead.
    readonly property real lateral: Math.hypot(Math.cos(map.yaw*map.rad),
                                              Math.sin(map.pitch)*Math.sin(map.yaw*map.rad))
    readonly property real lift: map.spatial ? Math.cos(map.pitch)*(map.unified ? map.depth : 1) : 0
    function verticalInk(c, signalInk, output, age) {
        if (!signalInk) return
        const r=radiusAt(signalInk,age)*.66
        const alpha=opacityAt(signalInk,output,age)*.24*lift
        if (alpha<.006) return
        const half=r*(.32+.16*signalInk.weight)
        const span=half*Math.sqrt(1+(signalInk.spread**2-1)*lateral*lateral)
        const sag=half*half/(2*r)
        const width=(.48+.26*signalInk.pressure)*(output ? 1 : .57)
        c.fillStyle=output ? outputInk : inputInk
        c.globalAlpha=alpha
        c.beginPath()
        for (const side of [-1,1]) {
            const y=side*(r-sag)*lift
            c.moveTo(-span,y)
            c.quadraticCurveTo(0,side*((r+sag)*lift+width),span,y)
            c.quadraticCurveTo(0,side*((r+sag)*lift-width),-span,y)
        }
        c.fill()
    }

    // The staff samples the last third of a second. Each line inherits
    // the colour and position of the brush that passed the previous line.
    // Interpolate by timestamp so block size doesn't set the trail speed.
    readonly property real lag: 78
    function traces(now) {
        const rows=[]
        let j=history.length-1
        for (let i=0;i<5;i++) {
            const at=now-(motion ? i*lag : 0)
            while (j>0 && history[j].born>at) --j
            const a=history[j], next=history[j+1]
            const b=next && !next.onset ? next : a
            const f=motion && b!==a ? ease((at-a.born)/Math.max(1,b.born-a.born)) : 0
            const elapsed=motion ? Math.max(0,at-b.born) : 0
            const fade=1-ease((elapsed-65)/260)
            const turn=a.turn+(b.turn-a.turn)*f+Math.min(100,elapsed)*b.speed
            rows.push({a:a,b:b,f:f,fade:fade,turn:turn,ready:!motion || at>=a.born})
        }
        return rows
    }
    readonly property color lowInk: Theme.pencil ? "#bc401e" : "#ff6240"
    readonly property color midInk: Theme.pencil ? "#6923a2" : "#c058ff"
    readonly property color highInk: Theme.pencil ? "#00717c" : "#34ffdc"

    function tone(bass, mid, high) {
        const warm=bass*bass+mid*mid+.001
        const colour=Theme.mix(lowInk,midInk,mid*mid/warm)
        return Theme.mix(colour,highInk,Math.min(1,2*high*high/(warm+high*high)))
    }

    // One scratch path for the inside of a tapered stroke. Both sides
    // use the same contour, even where two successive lines cross.
    readonly property var inner: new Float32Array(2*nib.length)
    function staff(c, rows, output) {
        const key=output ? "output" : "input"
        const points=nib, ax=aimX, ay=aimY, pitch=Math.sin(map.pitch)
        const base=output ? outputInk : inputInk
        const yaw=map.yaw*map.rad, ca=Math.cos(yaw), sa=Math.sin(yaw)
        // Orthographic projection of a rippled shell around the emitter.
        // At the top only its plan remains. At low angles the arcs pass
        // above and below the source instead of collapsing into the floor.
        const heightAxis=map.unified && map.tilt<90 ? lift : 0
        const shell=heightAxis*heightAxis
        if (!rows[0].a[key]) return
        const flat=map.unified ? 1-map.depth : 0
        const flatten=1-.45*flat
        const back=inner
        for (let i=4;i>=0;--i) {
            const row=rows[i], a=row.a[key], b=row.b[key] || a
            if (!row.fade || !a) continue
            const f=row.f, k=i-2
            const bass=a.bass+(b.bass-a.bass)*f
            const mid=a.middle+(b.middle-a.middle)*f
            const high=a.high+(b.high-a.high)*f
            const weight=a.weight+(b.weight-a.weight)*f
            const loadKey=key+"Load"
            const start=row.a[loadKey], end=row.b[loadKey] ?? start
            const pulse=row.ready ? start+(end-start)*f : 0
            // Interpolate the control snapshot on the same clock as the
            // audio. The five curves open progressively, like a hand fan.
            const fan=output ? row.a.fan+(row.b.fan-row.a.fan)*f : 0
            const focus=output ? row.a.focus+(row.b.focus-row.a.focus)*f : 0
            const stretch=output ? row.a.stretch+(row.b.stretch-row.a.stretch)*f : 0
            const order=output ? row.a.order+(row.b.order-row.a.order)*f : 0
            const turn=row.turn+(output ? row.a.turnOffset+(row.b.turnOffset-row.a.turnOffset)*f : 0)
                       +fan*k*.34-order*.94
            const dx=Math.cos(turn), dy=Math.sin(turn)
            const pressure=(.88+.85*weight+2.4*pulse)*(output ? 1 : .56)/Math.sqrt(pitch+.24*heightAxis)
            const spread=Math.sqrt(a.spread+(b.spread-a.spread)*f)*(1+.5*flat)*(1+stretch)
            const shift=a.shift+(b.shift-a.shift)*f
            const latitude=k*.44
            const radius=(48+(9+5*fan)*k*(1-.7*shell)+8*weight+8*bass+12*pulse)*
                         (1-.32*focus)*(1-.33*shell*latitude*latitude)
            // Twist the delayed contours through one another. The broad
            // swell follows bass, mids turn three lobes the other way and
            // transients curl the tips. Rotate the basis once per line.
            const swell=4+10*bass+5*pulse, bloom=2+14*mid, curl=14*high
            const u=turn*.83+.63*k, v=-turn*1.13+.52*k, w=turn*1.67-.72*k
            const ax2=swell*Math.cos(u), ay2=swell*Math.sin(u)
            const ax3=bloom*Math.cos(v), ay3=bloom*Math.sin(v)
            const ax5=curl*Math.cos(w), ay5=curl*Math.sin(w)
            const limit=82/spread
            const relief=(1-.68*focus)/62
            const incline=.55+turn*.36+k*.42
            const altitude=heightAxis*(.57+.14*bass+.1*pulse)*(1-.42*focus)
            const zx=altitude*Math.cos(incline), zy=altitude*Math.sin(incline)
            const bandHeight=heightAxis*(9+latitude*(26+10*fan+7*bass))*(1-.32*focus)
            // Project the two axes once per contour. The signed area
            // lets the nib change sides continuously as it turns edge-on.
            const xx=ca*spread, xy=-sa*flatten
            const yx=pitch*sa*spread-zx, yy=pitch*ca*flatten-zy
            const area=xx*yy-xy*yx
            const nibLift=heightAxis*area/Math.sqrt(area*area+.02)
            // Ink stays red during recording, including the oldest trail.
            const pigment=controller.recording || !row.ready ? base :
                          Theme.mix(base,tone(bass,mid,high),output ? .96 : .57)
            const gx=radius*(xx*dx+xy*dy)
            const gy=radius*(yx*dx+yy*dy)
            const gradient=c.createLinearGradient(-gx,-gy-bandHeight,gx,gy-bandHeight)
            gradient.addColorStop(0,base)
            gradient.addColorStop(.47,Theme.mix(base,pigment,.64))
            gradient.addColorStop(.85,pigment)
            gradient.addColorStop(1,Theme.mix(pigment,base,.28))
            c.fillStyle=gradient
            c.globalAlpha=row.fade*(row.ready ? 1 : .32)*(1-.068*i)*
                          Math.min(1,.53+.55*weight+.65*pulse)*(output ? 1 : .72)
            c.beginPath()
            for (let j=0;j<points.length;j++) {
                const p=points[j]
                const facing=p.x*dx+p.y*dy
                const face=.5+.5*facing
                const load=.44+(1.36+.35*high)*face*face*face*face
                const taper=(.82+.18*(p.x*ax+p.y*ay))*(1+shift*p.x)
                const warp=p.x2*ax2+p.y2*ay2+p.x3*ax3+p.y3*ay3+p.x5*ax5+p.y5*ay5
                const r=radius*Math.max(.28,1+warp*relief)+2*bass*facing
                const stroke=Math.min(.85*r,pressure*taper*load*p.load)
                const highEdge=r+stroke, lowEdge=r-stroke
                const outer=highEdge<limit ? highEdge : limit+(highEdge-limit)/(1+(highEdge-limit)*spread/16)
                const innerEdge=lowEdge<limit ? lowEdge : limit+(lowEdge-limit)/(1+(lowEdge-limit)*spread/16)
                const x=xx*p.x+xy*p.y
                const y=yx*p.x+yy*p.y-.14*altitude*p.y2
                // At grazing angles a radial stroke can project to zero.
                // Give its nib a screen-space normal to the tilted ring.
                const tx=xy*p.x-xx*p.y, ty=yy*p.x-yx*p.y
                const lip=nibLift ? stroke*nibLift/(.62+Math.sqrt(tx*tx+ty*ty)) : 0
                const ox=ty*lip, oy=-tx*lip
                if (!j) c.moveTo(outer*x+ox,outer*y-bandHeight+oy)
                else c.lineTo(outer*x+ox,outer*y-bandHeight+oy)
                back[2*j]=innerEdge*x-ox
                back[2*j+1]=innerEdge*y-bandHeight-oy
            }
            for (let j=back.length-2;j>=0;j-=2) c.lineTo(back[j],back[j+1])
            c.closePath()
            c.fill()
            if (output && pulse>.17 && Theme.finish==="retraced") {
                c.lineWidth=.65
                c.strokeStyle=pigment
                c.globalAlpha*=.45
                c.stroke()
            }
        }
    }
    function ease(t) {
        const x=Math.max(0,Math.min(1,t))
        return x*x*(3-2*x)
    }

    // Each return is a single brush stroke. Share the rim tangent and
    // pressure between the two legs so neither jumps at the turn.
    function returns(c,mark,elapsed) {
        if (!mark.input || !mark.arrival || (motion && elapsed>=mark.arrival)) return
        const ink=mark.input, unit=map.scaleUnit*map.zoom
        const pitch=Math.sin(map.pitch)
        c.fillStyle=controller.recording ? outputInk : Theme.mix(outputInk,mark.tint,.54)
        const twist=Math.sin(mark.turn)*(.11+.25*ink.middle+.28*ink.high)
        for (let i=0;i<6;i++) {
            const duration=mark.clock*mark.rays[3*i], hit=mark.rays[3*i+1]
            const rms=mark.rays[3*i+2]
            if (!duration || !rms || hit<=0 || hit>=1) continue
            const t=motion ? elapsed/duration : hit
            if (t>=1) continue
            // Keep the measured times at contact and arrival. The main
            // wave carries the attack. Let the edge pick it up gradually.
            const phase=t<hit ? (t-hit)/hit : (t-hit)/(1-hit)
            // A soft knee keeps faint returns legible without flattening
            // loud reflections into the same weight. No unmetered rays.
            const gain=rms/(rms+.115*ink.rms)
            const contact=ease(1-Math.abs(phase)*3)
            const strength=ease(1+phase)*gain*(1-ease((phase-.29)/.71))
            const alpha=(.08+ink.opacity*.92)*strength*(1+.38*contact)
            if (alpha<.003) continue
            const edge=map.contacts[i]
            const dx=edge[0]-map.width/2, dy=(edge[1]-map.height/2)/pitch
            const r=Math.hypot(dx,dy)
            if (r<1) continue
            const u=phase*phase*(2-Math.abs(phase))
            const x=edge[0]+((phase<0 ? origin.x : map.width/2)-edge[0])*u
            const y=edge[1]+((phase<0 ? origin.y : map.height/2)-edge[1])*u

            // Spread across the sheet in its own plane, using the same
            // foreshortening as the long strands. Leave both tips hair-thin.
            const opening=1+.35*mark.order*phase
            const extent=unit*(.15+.26*ease(phase+.57))*opening
            // Keep the tips inside the sheet at contact. Let the curve
            // reverse as the centre leaves the edge, clear of the clip.
            const bend=extent*(.38-.73*ease((phase+.04)/.62))
            const pressure=unit/250*(1.15+.72*ink.pressure)*(.8+.75*gain+.33*contact)/Math.sqrt(pitch)
            c.globalAlpha=Math.min(1,alpha)
            // Offset the two handles equally and oppositely so the
            // centre still touches the wall at the measured instant.
            // Project here instead of saving the clip for every ray.
            const nx=dx/r, ny=pitch*dy/r, tx=-dy/r*extent, ty=pitch*nx*extent
            const sweep=(twist+.48*mark.order)*extent*(i%2 ? 1 : -1)
            const tipX=x-nx*bend, tipY=y-ny*bend
            const left=bend/3+sweep, right=bend/3-sweep
            const lx=x+nx*left-tx*.48, ly=y+ny*left-ty*.48
            const hx=x+nx*right+tx*.48, hy=y+ny*right+ty*.48
            const px=nx*pressure, py=ny*pressure
            c.beginPath()
            c.moveTo(tipX-tx,tipY-ty)
            c.bezierCurveTo(lx+px,ly+py,hx+px*.38,hy+py*.38,tipX+tx,tipY+ty)
            c.bezierCurveTo(hx-px*.38,hy-py*.38,lx-px,ly-py,tipX-tx,tipY-ty)
            c.fill()
        }
    }
    onPaint: {
        const c=getContext("2d")
        c.reset()
        if (!history.length) return
        c.scale(width/map.width,height/map.height)
        const x=origin.x, y=origin.y
        const scale=map.scaleUnit*map.zoom/250
        const now=Date.now()
        // All readings share the actual paper clip, including elevated
        // sources. Only the origin moves when the source changes height.
        map.clipSheet(c,true)
        c.save()
        c.translate(x,y)
        c.scale(scale*map.aspect,scale)
        const rising=lift>.02 && !map.unified
        const latest=history[history.length-1]
        const age=motion ? Math.max(0,(now-latest.born)/lifetime) : 0
        if (age<.6) {
            if (rising) {
                verticalInk(c,latest.output,true,.31+Math.max(0,age-.07))
                verticalInk(c,latest.input,false,.31+Math.max(0,age-.07))
            }
            const rows=traces(now)
            staff(c,rows,false)
            staff(c,rows,true)
        }
        c.restore()
        if (reflecting) {
            map.clipSheet(c)
            for (const mark of history) returns(c,mark,Math.max(0,now-mark.born))
        }
        c.translate(x,map.sy)
        c.scale(scale,scale)
        // Thin the ink immediately under the two glyphs.
        c.globalAlpha=1
        c.globalCompositeOperation="destination-out"
        for (const pt of [[0,0,24],[(map.width/2-x)/scale,(map.height/2-map.sy)/scale,32]]) {
            const r=pt[2], lift=c.createRadialGradient(pt[0],pt[1],0,pt[0],pt[1],r)
            lift.addColorStop(0,"#ffffff")
            lift.addColorStop(.3,"#e0ffffff")
            lift.addColorStop(1,"#00ffffff")
            c.fillStyle=lift
            c.fillRect(pt[0]-r,pt[1]-r,2*r,2*r)
        }
    }
}
