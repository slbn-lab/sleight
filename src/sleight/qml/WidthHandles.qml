import QtQuick

// Project the drag paths once for motion and picking. Keep the central marks
// available for placement and Focus even when the view puts them together.
Item {
    id: handles
    anchors.fill: parent
    required property var field
    required property real earRadius
    required property real depth
    required property real bearing
    required property real separation
    required property real triangleScale
    required property string activePart
    required property bool previewBeside
    readonly property color paperInk: Theme.pencil ? Theme.graphite : Theme.selected
    readonly property color emitterInk: Theme.pencil ? Theme.direct : Theme.accent
    required property point source
    // Bearing's base lies 4.24 logical pixels toward the listener.
    required property real sheetAngle
    function triangleOffset(p,a,d) {
        return Qt.point(p.x+d*Math.cos(a),p.y+d*Math.sin(a)*field.glyphDepth)
    }
    readonly property point base: triangleOffset(source,sheetAngle,4.24*triangleScale)
    readonly property point ears: Qt.point(width/2, height/2)
    function offset(p, a, d) { return Qt.point(p.x+Math.cos(a)*d,p.y+Math.sin(a)*d) }
    function distance(p,q) { return Math.hypot(p.x-q.x,p.y-q.y) }
    function edge(p) { return Math.min(p.x,p.y,width-p.x,height-p.y) }

    function clearance(p,start,a,travel) {
        const dx=p.x-start.x, dy=p.y-start.y, u=Math.cos(a), v=Math.sin(a)
        const along=Math.min(travel,Math.max(0,dx*u+dy*v))
        return Math.hypot(dx-along*u,dy-along*v)
    }
    function track(start,a,travel) {
        return {start,a,travel,end:offset(start,a,travel)}
    }
    function separated(one,two,gap) {
        if (clearance(one.start,two.start,two.a,two.travel)<gap ||
            clearance(one.end,two.start,two.a,two.travel)<gap ||
            clearance(two.start,one.start,one.a,one.travel)<gap ||
            clearance(two.end,one.start,one.a,one.travel)<gap) return false
        const turn=two.a-one.a, cross=Math.sin(turn)
        if (Math.abs(cross)<.0001) return true
        const dx=two.start.x-one.start.x, dy=two.start.y-one.start.y
        const u=(dx*Math.sin(two.a)-dy*Math.cos(two.a))/cross
        const v=(dx*Math.sin(one.a)-dy*Math.cos(one.a))/cross
        return u<0 || u>one.travel || v<0 || v>two.travel
    }
    function fits(rail,occupied) {
        if (edge(rail.start)<10 || edge(rail.end)<10) return false
        for (const other of occupied)
            if (!separated(rail,other.rail,other.gap)) return false
        return true
    }
    readonly property var lengths: [180,160,140,120,100,80,60,44,30,18,10]
    readonly property var marks: [{rail:track(source,0,0),gap:32},{rail:track(ears,0,0),gap:26}]
    readonly property real rearward: field.forward+Math.PI/2
    // Width order is a position between these two marks. Reserve that
    // line before laying out the other grips, even for a short stroke.
    readonly property var orderRoute: {
        const middle=offset(source,bearing,separation/2)
        const travel=Math.min(180,separation-60)
        if (travel>=20)
            return {rail:track(offset(middle,bearing,-travel/2),bearing,travel),beside:false}
        // In a tight projection use a short parallel stroke on a fixed
        // side so crossing the centreline cannot flip the square over.
        const centre=offset(middle,bearing+Math.PI/2,40)
        return {rail:track(offset(centre,bearing,-30),bearing,60),beside:true}
    }
    readonly property var axis: at(orderRoute.rail,"order",orderRoute.rail.start,orderAmount)
    readonly property var reserved: [...marks,{rail:orderRoute.rail,gap:18}]
    property var movingFocus: null
    readonly property var focusTrack: field.batchingLayout && movingFocus ? movingFocus : solveFocus()
    function solveFocus() {
        const back=Math.max(27,(Theme.pencil ? 32 : 24)*depth+7)
        const start=offset(ears,rearward,back)
        if (!visible) return track(start,rearward,10)
        for (const travel of lengths) {
            for (const shift of [0,36,-36,56,-56,80,-80,110,-110]) {
                const rail=track(offset(start,field.forward,shift),rearward,travel)
                if (fits(rail,reserved)) return rail
            }
        }
        return track(start,rearward,10)
    }
    function at(rail,kind,center,amount) {
        return {kind,center,a:rail.a,travel:rail.travel,amount,p:offset(rail.start,rail.a,rail.travel*amount)}
    }
    readonly property var apex: at(focusTrack,"focus",ears,focusAmount)

    // Each pair shares a reach and travel. Reflect its rays about the
    // bearing of the triangle or the fore-aft axis of the crescent.
    function pairRail(path,side,focus) {
        const a=path.axis+side*(Math.PI/2+path.turn+path.fan*focus)
        return track(offset(path.origin,a,path.reach+path.fan*22*focus),a,path.travel)
    }
    function pair(kind,origin,axis,occupied) {
        const spread=kind==="spread"
        const reach=spread ? 24 : 31
        const rest={kind,origin,axis,reach,fan:0,turn:0,travel:10}
        if (!visible) return rest
        const path=Object.assign({},rest)
        const regular=findPair(path,lengths,[0],[0,14,30],occupied)
        // A mark at the edge, or two nearly coincident marks, can leave
        // room only farther along the same axis of symmetry.
        return regular || findPair(path,[100,80,60,44,30,18,10],
                                  [26,-26,52,-52,78,-78,104,-104,130,-130],[0,22,44,66],occupied) || rest
    }
    function pairFits(path,focus,occupied) {
        const one=pairRail(path,-1,focus)
        if (!fits(one,occupied)) return false
        const two=pairRail(path,1,focus)
        return fits(two,occupied) && separated(one,two,20)
    }
    function findPair(path,spans,shifts,extensions,occupied) {
        const origin=path.origin, reach=path.kind==="spread" ? 24 : 31
        for (const travel of spans) {
            path.travel=travel
            for (const shift of shifts) {
                path.origin=offset(origin,path.axis,shift)
                for (const turn of [0,.24,-.24,.48,-.48,.78,-.78,1.02,-1.02]) {
                    path.turn=turn
                    for (const extra of extensions) {
                        path.reach=reach+extra
                        // Every fan has the same zero-focus path. Reject
                        // a blocked pair once, including during a resize.
                        if (!pairFits(path,0,occupied)) continue
                        if (path.kind==="spread") return path
                        for (const fan of [.5,.32,.18,.08,0]) {
                            path.fan=fan
                            if (Math.abs(turn+fan)>1.14) continue
                            if (!fan || fanSamples.every(f => !f || pairFits(path,f,occupied))) return path
                        }
                    }
                }
            }
        }
        path.origin=origin
        return null
    }
    readonly property var fanSamples: [0,.125,.25,.375,.5,.625,.75,.875,1]
    function reserve(occupied,path,gap) {
        for (const f of path.fan ? fanSamples : [0])
            for (const side of [-1,1])
                occupied.push({rail:pairRail(path,side,f),gap})
    }
    property var movingPaths: null
    readonly property var paths: field.batchingLayout && movingPaths ? movingPaths : solvePaths()
    function solvePaths() {
        const occupied=[...reserved,{rail:focusTrack,gap:18}]
        const spread=pair("spread",base,bearing,[{rail:marks[0].rail,gap:20},...occupied.slice(1)])
        reserve(occupied,spread,23)
        const stereo=pair("stereo",ears,rearward,occupied)
        return [spread,stereo]
    }
    readonly property real focusAmount: soundmap.focus
    readonly property real spreadAmount: soundmap.emitterAngle/180
    readonly property real stereoAmount: soundmap.stereoWidth
    readonly property real orderAmount: soundmap.widthOrder
    readonly property var points: [].concat(...paths.map(path => {
        const spread=path.kind==="spread"
        return [1,-1].map(side => {
            const a=path.axis+side*Math.PI/2
            const center=spread ? triangleOffset(base,sheetAngle+side*Math.PI/2,7.3*triangleScale) :
                                  offset(ears,a,earRadius)
            return at(pairRail(path,side,focusAmount),path.kind,center,spread ? spreadAmount : stereoAmount)
        })
    }))
    readonly property var tracks: {
        const occupied=[{rail:focusTrack},{rail:orderRoute.rail}]
        for (const path of paths) reserve(occupied,path,0)
        return occupied.map(entry => entry.rail)
    }
    function blocksContact(x,y) {
        const p=Qt.point(x,y)
        return tracks.some(rail => clearance(p,rail.start,rail.a,rail.travel)<14)
    }

    // These links reveal the squares while crossing the open paper. Only
    // the marks themselves and the short gap between them accept a press.
    function nearSegment(p,start,end) {
        const angle=Math.atan2(end.y-start.y,end.x-start.x)
        return clearance(p,start,angle,distance(start,end))<10
    }
    function approach(x,y) {
        const p=Qt.point(x,y)
        for (const g of points)
            if (nearSegment(p,g.kind==="spread" ? source : ears,g.p)) return g.kind
        return nearSegment(p,ears,apex.p) ? "focus" : ""
    }
    function besideOrder(x,y) {
        const middle=Qt.point((source.x+ears.x)/2,(source.y+ears.y)/2)
        return orderRoute.beside && distance(Qt.point(x,y),ears)>11 && nearSegment(Qt.point(x,y),middle,axis.p)
    }
    // Undo the glyph's projection for the two painted corners. Keep a
    // clear centre even when a low view brings the two tips close.
    function sourceCorner(x,y) {
        if (Math.hypot(x-source.x,(y-source.y)/field.glyphDepth)<6*triangleScale ||
            Math.hypot(x-ears.x,y-ears.y)<8) return null
        for (let i=0;i<2;i++) {
            const g=points[i]
            if (Math.hypot(x-g.center.x,(y-g.center.y)/field.glyphDepth)<4) return g
        }
        return null
    }
    function pick(x,y) {
        const p=Qt.point(x,y)
        const fromSource=distance(p,source), fromEars=distance(p,ears)
        if (fromSource<10) return sourceCorner(x,y)
        if (fromEars<8) return null
        let best=null, gap=10
        for (const g of [...points,axis,apex]) {
            const d=distance(p,g.p)
            if (d<gap && (d<5 || (fromSource>=11 && fromEars>=13))) { best=g; gap=d }
        }
        if (best) return best
        if (fromSource<Math.min(11,5*triangleScale) || fromEars<Math.min(13,earRadius-3)) return null
        for (const g of points)
            if (g.kind==="stereo" && distance(p,g.center)<5) return g
        if (fromSource<24) {
            const corner=sourceCorner(x,y)
            if (corner) return corner
        }
        if (fromSource>=30 && fromEars>=26 && nearSegment(p,source,ears)) {
            return axis
        }
        return null
    }

    readonly property bool listening: activePart==="focus" || activePart==="stereo"
    // Outline every reachable part of the current figure. The two shared
    // fills live on the field, so the third corner never adds a fourth focus.
    function target(part, side) {
        if (part==="spread") return corners.itemAt(side)
        if (part==="stereo") return corners.itemAt(2+side)
        if (side) return null
        return part==="focus" ? rear : part==="order" ? corners.itemAt(4) : null
    }
    Rectangle {
        id: rear
        objectName: "focusGrip"
        visible: handles.listening
        width: 6; height: 6
        transform: Scale { origin.y: 3; yScale: handles.field.gripDepth }
        x: handles.apex.p.x-3; y: handles.apex.p.y-3
        color: "transparent"
        border.color: handles.emitterInk
    }

    // Hover and editing share the same projection as picking. Pressing
    // a visible square never repositions it or creates a second marker.
    Repeater {
        id: corners
        model: 5
        delegate: Rectangle {
            required property int index
            objectName: "widthGrip"+index
            readonly property var grip: index===4 ? handles.axis : handles.points[index]
            visible: handles.activePart===grip.kind || (grip.kind==="stereo" && handles.listening) ||
                     (index===4 && handles.previewBeside && !handles.listening)
            width: 6
            height: 6
            transform: Scale { origin.y: 3; yScale: handles.field.gripDepth }
            x: grip.p.x-width/2
            y: grip.p.y-height/2
            color: "transparent"
            border.color: grip.kind==="spread" ? handles.emitterInk : handles.paperInk
        }
    }
}
