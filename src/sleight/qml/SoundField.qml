import QtQuick
import "Travel.js" as Travel
import "Folds.js" as Folds
import "Pencil.js" as Pencil

Item {
    id: field
    objectName: "soundField"
    required property bool motion
    required property bool waveMotion
    property real quiet: 0
    property real dragSpan: 0
    readonly property bool unified: soundmap.unifiedView
    readonly property bool combined: unified || spatial && !soundmap.classic
    readonly property int stereoScale: 200
    readonly property string spreadLabel: unified ? "source spread" : "3D width"
    readonly property string wideningLabel: unified ? "widening" : "stereo width"
    readonly property string orderLabel: unified ? "widening order" : "width order"
    property string widthEditing: ""
    // A wheel has no release signal. Briefly retain the last actual
    // position between detents, without animating or changing the value.
    function widthStep(part) {
        if (!adjusting && widthEditing!==part) {
            stepHold.part=part
            stepHold.restart()
        }
    }
    Timer { id: stepHold; property string part; interval: 420 }
    onWidthEditingChanged: stepHold.stop()
    onAdjustingChanged: stepHold.stop()
    onCombinedChanged: stepHold.stop()
    property string widthPointed: ""
    property bool widthDragging: false
    readonly property string widthRow: widthDragging ? widthEditing :
                                       adjusting || mouse.containsMouse ? "" : widthPointed || widthEditing
    property int face: 0
    readonly property bool six: soundmap.wallCount>0
    readonly property bool separate: soundmap.wallCount===12
    readonly property string faceName: soundmap.faces[face]
    readonly property real wallDistance: soundmap.boundaries[face]
    // Linked walls share a blank. Legacy walls still scale independently.
    readonly property var dimensions: soundmap.microRoom ? [1,1,1,1,1,1] :
        soundmap.wallDistances.map(d=>1+.036*(Math.min(d,9)-5)+.005*Math.max(0,d-9))
    readonly property real material: soundmap.boundaries[face+6]
    readonly property int lastMaterial: soundmap.materials.length-1
    function materialLabel(value, shortName=false) {
        const n=value*lastMaterial, at=Math.round(n)
        if (at===n) return soundmap.materials[at]
        if (shortName) return "≈ " + soundmap.materials[at]
        return soundmap.materials[Math.floor(n)]+" / "+soundmap.materials[Math.ceil(n)]
    }
    function nextMaterial() {
        const next=Math.floor(material*lastMaterial)+1
        setMaterial(next>lastMaterial ? 0 : next/lastMaterial)
    }
    function setMaterial(n) {
        if (separate) soundmap.editWall(face,wallDistance,n)
        else soundmap.setSoftness(n)
    }
    // A slider or camera move changes several projections in succession.
    // Resolve collisions once after those changes, in picking order. On
    // release or cancellation the synchronous bindings take over immediately.
    required property bool sliderMoving
    readonly property bool batchingLayout: spatial && (gliding || glide.running || mouse.mode==="orbit" ||
                                           mouse.mode==="walls" || sliderMoving)
    property var movingContacts: null
    property bool gripsMoved: false
    function settleLayout() {
        if (!batchingLayout) return
        if (gripsMoved || !grips.movingPaths) {
            grips.movingFocus=grips.solveFocus()
            grips.movingPaths=grips.solvePaths()
        }
        gripsMoved=false
        movingContacts=solveContacts()
    }
    function queueLayout(updateGrips=false) {
        if (!batchingLayout) return
        if (updateGrips) gripsMoved=true
        Qt.callLater(settleLayout)
    }
    onBatchingLayoutChanged: {
        if (batchingLayout) settleLayout()
        else {
            grips.movingFocus=null
            grips.movingPaths=null
            movingContacts=null
        }
    }
    onContactRimChanged: queueLayout()
    onYawChanged: queueLayout()
    onTiltChanged: queueLayout()
    readonly property var contacts: batchingLayout && movingContacts ? movingContacts : solveContacts()
    function solveContacts() {
        // A held grip owns the pointer. Recheck rim collisions once on
        // release instead of moving the six reflection targets under it.
        if (!spatial) {
            // Six picks on the visible blank, away from the two width tips.
            const x=width/2, y=height/2, r=wings.reach, h=wings.extent
            return [[x-.59*r,y],[x+.59*r,y],[x,y-.4*h],[x,y+.75*h],
                    [x-.37*r,y-.43*h],[x+.37*r,y+.52*h]]
        }
        if (mouse.mode==="focus" || mouse.widthPart(mouse.mode)) return mouse.pressContacts
        const a=yaw*rad, s=Math.sin(pitch)
        // As depth flattens, fan the two depth contacts to the left of
        // the crescent and the height contacts to its right, clear of grips.
        const fan=.79*(1-s)*(1-s)
        const rays=[-90,90,0,180].map(deg=>{
            const angle=a+deg*rad, depth=Math.cos(angle)
            return [Math.sin(angle)-fan*depth*depth,-s*depth]
        })
        const heightX=.52*s+fan
        rays.push([heightX,-s],[heightX,s])
        const result=[], openings=linkedPaper ? folds[0].openings : null
        for (const [u,v] of rays) {
            // A projected grip may occupy the rim at compact sizes.
            // Walk along that same edge until the two targets are distinct.
            let first=null, chosen=null
            for (const offset of [0,.12,-.12,.25,-.25,.42,-.42,.65,-.65]) {
                const angle=Math.atan2(v/s,u)+offset
                const p=Folds.rim(contactRim,width/2,height/2,aspect*Math.cos(angle),s*Math.sin(angle),openings)
                if (!p) continue
                if (!first) first=p
                if (Math.hypot(p[0]-grips.source.x,p[1]-grips.source.y)<32 || Math.hypot(p[0]-width/2,p[1]-height/2)<28) continue
                if (combined && grips.blocksContact(p[0],p[1]) || unified && paperGripAt(p[0],p[1])) continue
                if (result.some(q=>Math.hypot(q[0]-p[0],q[1]-p[1])<23)) continue
                chosen=p
                break
            }
            result.push(chosen || first || [width/2,height/2])
        }
        return result
    }
    function faceAt(x,y) {
        let best=Infinity, index=0
        for (let i=0;i<6;i++) {
            const p=contacts[i], d=Math.hypot(x-p[0],y-p[1])
            if (d<best) { best=d; index=i }
        }
        return index
    }
    function nearContact(x,y) {
        const p=contacts[faceAt(x,y)]
        return Math.hypot(x-p[0],y-p[1])<Math.max(19,scaleUnit*.14)
    }
    property bool sourcePointed: false
    property bool wallPointed: false
    property bool listenerPointed: false
    property real sourceLight: sourcePointed || contact==="source" || contact==="height" ? 1 : 0
    property real listenerLight: listenerPointed || contact==="focus" || contact==="listen" ? 1 : 0
    property real wallLight: wallPointed || contact==="walls" || contact==="softness" || contact==="cutoff" ? 1 : 0
    component Response: NumberAnimation { duration: 150; easing.type: Easing.InOutQuad }
    Behavior on sourceLight { enabled: field.motion; Response {} }
    Behavior on listenerLight { enabled: field.motion; Response {} }
    Behavior on wallLight { enabled: field.motion; Response {} }
    // One rule for the mouse: drag a thing to move it, roll on it to change
    // its third quality, and use the right button to do either slowly.
    readonly property string focusHint: "drag or roll on the crescent for focus"
    readonly property alias correlation: wings.correlation
    property bool wingPointed: false
    property real unfolding: spatial ? 0 : 1
    Response { id: unfoldTurn; target: field; property: "unfolding" }
    onSpatialChanged: {
        unfoldTurn.stop()
        if (!motion) unfolding=spatial ? 0 : 1
        else {
            unfoldTurn.to=spatial ? 0 : 1
            unfoldTurn.start()
        }
    }
    readonly property real earY: height*(.5+.15*unfolding)
    readonly property bool spatial: unified || soundmap.binaural
    readonly property real depth: soundmap.placementOn ? soundmap.placementAmount : 0
    readonly property real rad: Math.PI / 180
    // The menu and both cycling gestures use this order. Leave a little
    // floor visible in the two low views so depth remains draggable.
    readonly property var views: [
        {name: "top", tilt: 90, yaw: 0},
        {name: "angled", tilt: 45, yaw: 0},
        {name: "front", tilt: 12, yaw: 0},
        {name: "side", tilt: 12, yaw: 90}
    ]
    property point camera: Qt.point(views[0].yaw,initialTilt)
    property alias yaw: field.camera.x
    // Stereo pan has no camera menu and retains its original projection.
    readonly property real initialTilt: spatial ? views[0].tilt : 76
    property alias tilt: field.camera.y
    property int destinationIndex: 0
    readonly property int viewIndex: glide.running ? destinationIndex :
        views.findIndex(pose => Math.abs(tilt-pose.tilt)<.001 && Math.abs(yaw-pose.yaw)<.001)
    readonly property string viewName: viewIndex < 0 ? "free" : views[viewIndex].name
    readonly property int nextView: (viewIndex+1) % views.length
    readonly property real pitch: tilt*rad
    readonly property real glyphDepth: .42+.58*Math.sin(pitch)
    readonly property real gripDepth: .68+.32*Math.sin(pitch)
    // Plan and front views foreshorten the room differently. Point at the
    // projected front, including during a change of view.
    readonly property real forward: Math.atan2(radiusX*Math.sin(yaw*rad),
                                               radiusY*Math.cos(yaw*rad))
    // Reserve the rim and the marker at the top of the arc for every tilt.
    readonly property real scaleUnit: Math.max(1, Math.min(width*.48, height*.47, height/2-12))
    // Expand the paper and orbit together, leaving glyphs and hit slop
    // in screen pixels. Vertical travel still fits between the two rows.
    readonly property real aspect: width/Math.max(1,height)
    readonly property real radiusX: scaleUnit*aspect
    readonly property real radiusY: scaleUnit*Math.sin(pitch)
    readonly property real span: linkedPaper || soundmap.microRoom ? .92 :
                                 spatial ? .84 + .16*soundmap.breadth : .66 + .34*soundmap.breadth
    readonly property real rise: Math.min(height/2-radiusY-2, (8 + scaleUnit*.30*soundmap.room)*Math.cos(pitch))*
                                 (unified ? .3+.7*depth : 1)
    readonly property real az: (soundmap.placement[0]+yaw)*rad
    readonly property real el: soundmap.placement[1]*rad
    // Use the same horizontal span for drawing and picking. Distance is in metres.
    // Equal ratios occupy equal radial travel. Level follows inverse distance.
    readonly property real farRadius: folded ? Folds.forms[Theme.shape].reach : .81
    // Keep the same radial travel across all four sheets.
    readonly property real nearRadius: folded ? farRadius-.32 : .36
    readonly property real logScale: (farRadius-nearRadius)/Math.log(6)
    readonly property real reach: soundmap.microRoom ? (nearRadius+farRadius)/2 : nearRadius+logScale*Math.log(soundmap.placement[2])
    readonly property real sx: width/2 + zoom*(spatial ? radiusX*reach*Math.cos(el)*Math.sin(az) : radiusX*.86*soundmap.position)
    readonly property real floorY: height/2 - zoom*(spatial ? radiusY*reach*Math.cos(el)*Math.cos(az) : radiusY*.48)
    readonly property real sy: floorY - zoom*(spatial ? scaleUnit*reach*Math.sin(el)*Math.cos(pitch) : 0)
    property bool keyboardFocus: false
    readonly property bool showingHint: mouse.containsMouse || keyboardFocus || !!mouse.mode
    readonly property string hint: (mouse.mode && mouse.fine ? "slowly  ·  " : "") + gestureHint
    // A six-surface fold reserves consecutive left clicks for cycling.
    readonly property string wallHint: (separate ? soundmap.faces[litFace] : "linked") + "  ·  " +
        materialLabel(soundmap.boundaries[litFace+6]) +
        (mouse.mode ? "  ·  "+(soundmap.microRoom ? 2*wallDistance : wallDistance).toFixed(2)+" m  ·  "+Math.round(material*100)+"% soft  ·  Esc to undo" :
        "  ·  drag clockwise for reflections, out for "+(soundmap.microRoom ? "size" : "distance")+"  ·  click to cycle  ·  roll to blend")
    readonly property string gestureHint: unified && mouse.paperPart(mouse.mode) ?
        (mouse.mode==="depth" ? "placement" : mouse.mode==="breadth" ? "breadth" : "final width") +
        "  ·  " + Math.round(mouse.imageAmount(mouse.mode)*(mouse.mode==="wing" ? 200 : 100)) +
        "%  ·  Esc or the other button undoes" :
        unified && mouse.hit==="wing" ? "outer edge  ·  pull or pinch for final width" :
        unified && mouse.hit==="breadth" ? "inner crease  ·  drag up for breadth" :
        unified && mouse.hit==="depth" ? "rear fold  ·  drag up for placement" :
        mouse.hit==="listen" ? (unified ? "hold for mono  ·  rear square for focus" : "hold the crescent for mono") :
        mouse.hit==="wing" ? "drag or pinch for width  ·  roll for softness" : six && (mouse.hit==="walls" || mouse.mode==="softness") ?
        wallHint : mouse.mode ? (
        mouse.mode==="reflections" ? "reflections  ·  "+soundmap.reflectionDb.toFixed(1)+" dB" :
        mouse.mode==="spread" ? spreadLabel+"  ·  " + Math.round(soundmap.emitterAngle) + "°" :
        mouse.mode==="stereo" ? wideningLabel+"  ·  " + Math.round(soundmap.stereoWidth*stereoScale) + "%" :
        mouse.mode==="order" ? (soundmap.stereoWidth ? orderLabel+"  ·  " + Math.round(soundmap.widthOrder*100) + "%" :
                                 "raise "+wideningLabel+" to hear the blend") :
        mouse.mode==="orbit" ? "turning the view, the sound stays" :
        mouse.mode==="height" ? "height" :
        mouse.mode==="source" ? (soundmap.microRoom ? "direction" : spatial ? "direction and distance" : "pan") :
        mouse.mode==="softness" ? (!soundmap.room ? "wall softness  ·  raise room to hear it" :
            !unified && !soundmap.breadth ? (combined ? "wall softness  ·  raise room width to hear it" : "wall softness  ·  raise breadth to hear it") : "wall softness") :
        mouse.mode==="walls" ? (combined ? "room width and room" : "breadth and room") :
        mouse.mode==="cutoff" ? "low bypass" : "focus  ·  "+Math.round(soundmap.focus*100)+"%") + "  ·  Esc or the other button undoes" :
        !mouse.hit ? (soundmap.microRoom ? "arrows for size and reflection level" : combined ? "arrows for room width and room" : "arrows for breadth and room") + (spatial ? "  ·  V for the view" : "") :
        (mouse.hit==="spread" ? "triangle corners  ·  drag apart for "+spreadLabel :
         mouse.hit==="stereo" ? "crescent tips  ·  drag apart for "+wideningLabel :
         mouse.hit==="order" ? (soundmap.stereoWidth ? orderLabel+"  ·  drag toward the triangle or crescent" :
                                orderLabel+"  ·  raise "+wideningLabel+" to hear the blend") :
         mouse.hit==="focus" ? (combined ? "crescent  ·  rear square for focus" : "crescent  ·  drag or roll for focus") :
         mouse.hit==="source" ? (unified && !depth ? "source direction  ·  pan is under mix" :
                                 soundmap.microRoom ? "source  ·  drag for direction  ·  roll for height" : spatial ? "source  ·  drag for direction and distance  ·  roll for height" :
                                           "source  ·  drag or roll for pan") :
         mouse.hit==="orbit" ? "floor  ·  drag to turn the view  ·  roll for height" :
         combined ? "wall  ·  drag out for room width, up for room  ·  roll for softness" :
         "wall  ·  drag out for breadth, up for room  ·  roll for softness") +
        "  ·  double-click resets"
    readonly property string adjusting: mouse.mode
    readonly property string contact: pinch.active ? "wing" : mouse.mode || (keyboardFocus && activeFocus &&
        !sourcePointed && !listenerPointed && !widthRow ? "walls" : mouse.hit)
    function cancelEdit() {
        if (pinch.active) {
            pinch.aborted=true
            soundmap.cancelGesture()
        } else mouse.cancel()
    }
    Keys.onEscapePressed: cancelEdit()
    onActiveFocusChanged: { keyboardFocus=activeFocus; if (!activeFocus) cancelEdit() }
    onWidthChanged: if (mouse && pinch) cancelEdit()
    onHeightChanged: if (mouse && pinch) cancelEdit()
    activeFocusOnTab: true
    Accessible.name: "sound field"
    Accessible.description: (unified ? "Pull an outer edge for final width, the inner crease for breadth or the rear fold for placement. Hold the crescent for mono. " :
                            !spatial ? "Drag the triangle to pan, pull either wing or pinch for width and hold the crescent for mono. " : "") +
                            "Drag a thing to move it, roll on it to change its third quality, and use the right button to do either slowly. " +
                            (soundmap.microRoom ? "Drag a fold for room size. Click to cycle materials or roll to blend. Arrows change size and reflection level. " :
                             six ? "Click a wall to cycle materials, roll to blend and drag for distance. " :
                                   "Double-click a thing to put it back. ") +
                            (six ? "Drag clockwise along a wall to raise reflections, counterclockwise to lower them. " : "") +
                            (combined ? "Drag triangle corners for 3D width. At the crescent, drag the rear square for focus and the outer squares for stereo width. Drag between the marks for width order." + (soundmap.microRoom ? "" : " Arrows change room width and room.") :
                             "Arrows change breadth and room.") + (spatial ? " V changes view." : "")
    Keys.onPressed: event => {
        if (mouse.mode) { event.accepted=true; return }
        keyboardFocus=true
        if (soundmap.microRoom && [Qt.Key_Left,Qt.Key_Right,Qt.Key_Up,Qt.Key_Down].includes(event.key)) {
            if (event.key===Qt.Key_Left || event.key===Qt.Key_Right)
                soundmap.editWall(face,Math.max(1,Math.min(soundmap.maxWallDistance,
                                  wallDistance + (event.key===Qt.Key_Left ? -.5 : .5))), material)
            else soundmap.setReflectionDb(Math.max(-25,Math.min(20,soundmap.reflectionDb+(event.key===Qt.Key_Up ? 1 : -1))))
            event.accepted=true
            return
        }
        switch(event.key) {
        case Qt.Key_Left: soundmap.setMap(Math.max(0,soundmap.breadth-.05),soundmap.room); break
        case Qt.Key_Right: soundmap.setMap(Math.min(1,soundmap.breadth+.05),soundmap.room); break
        case Qt.Key_Up: soundmap.setMap(soundmap.breadth,Math.min(1,soundmap.room+.05)); break
        case Qt.Key_Down: soundmap.setMap(soundmap.breadth,Math.max(0,soundmap.room-.05)); break
        case Qt.Key_V: if (spatial) changeView(); break
        default: return
        }
        event.accepted=true
    }
    function changeView(index = nextView) {
        const pose = views[index]
        glide.stop()
        destinationIndex = index
        if (!motion) {
            camera = Qt.point(pose.yaw,pose.tilt)
            return
        }
        // Approach from the nearer side of the rear seam.
        glide.from = Qt.point(pose.yaw + mouse.wrap(yaw - pose.yaw),tilt)
        glide.to = Qt.point(pose.yaw,pose.tilt)
        glide.start()
    }
    function resetView() { changeView(0) }
    PropertyAnimation {
        id: glide
        target: field; property: "camera"; duration: 240; easing.type: Easing.OutCubic
    }
    onMotionChanged: if (!motion) { unfoldTurn.stop(); unfolding=spatial ? 0 : 1; glide.complete(); ripple.complete() }
    onInitialTiltChanged: { glide.stop(); camera = Qt.point(views[0].yaw,initialTilt) }

    // Wall edges carry a short response from the actual point of contact.
    // Only ink travels. Both boundaries and the readouts follow the hand.
    property real travel: 1
    NumberAnimation { id: ripple; target: field; property: "travel"; from: 0; to: 1; duration: 230 }
    onVisibleChanged: if (!visible) { ripple.complete(); glide.complete() }
    function wallPoint(side, angle, up, inset=1) {
        const u=side*span*Math.sin(angle)*inset, v=Math.cos(angle)*inset
        const a=yaw*rad
        const x=u*Math.min(1.03,dimensions[u<0 ? 0 : 1]), z=v*Math.min(1.03,dimensions[v>0 ? 2 : 3])
        return Qt.point(width/2+radiusX*(x*Math.cos(a)+z*Math.sin(a)),
                        height/2-radiusY*(z*Math.cos(a)-x*Math.sin(a))-up)
    }
    readonly property real lip: .976-.042*soundmap.room
    // The same folded paper drives painting, wave clipping and picking.
    readonly property bool folded: Theme.shape !== "round"
    // Equal size ratios get equal travel, with the 10 m room halfway.
    readonly property bool linkedPaper: folded && (unified || soundmap.microRoom)
    readonly property real roomAmount: soundmap.microRoom ?
        Math.log(wallDistance)/Math.log(soundmap.maxWallDistance) : soundmap.room
    readonly property var folds: !folded ? [] : linkedPaper ? Folds.linkedOutline(Theme.shape) :
        Folds.outline(Theme.shape,.18+.82*roomAmount)
    // Fit the whole linked blank once per camera pose, so the geometry
    // and the source use the same frame at every room size.
    readonly property real linkedZoom: linkedPaper ?
        Folds.flatFit(Theme.shape,span,yaw*rad,(width/2-2)/radiusX,(height/2-2)/radiusY) : 1
    // Use one camera sample for the folds, vertical scale and fit. Updating
    // them separately projects intermediate views that never reach the screen.
    readonly property var projection: {
        const pose=camera
        const liftAmount=Math.max(0,Math.min(1,(51-pose.y)/39))
        const cameraLift=1-Math.pow(1-liftAmount,2)
        const opening=linkedPaper ? cameraLift : cameraLift*(.20+1.13*roomAmount)
        if (!folded) return {opening,paper:[],planes:[],zoom:1}
        const size=dimensions, angle=pose.y*rad, cosine=Math.cos(angle)
        const rx=radiusX, ry=scaleUnit*Math.sin(angle), lift=scaleUnit*cosine
        const cx=width/2, cy=height/2
        const shape=unified ? [depth,soundmap.breadth,soundmap.matrix[0]] : undefined
        const paper=Folds.unfold(folds,span,pose.x*rad,opening,size,
                                 linkedPaper ? roomAmount : undefined,shape)
        let across=1, down=1
        function xy(p) {
            const x=rx*p[0], vertical=-ry*p[1]-lift*p[2]
            const y=vertical*(1+(size[vertical<0 ? 4 : 5]-1)*cosine)
            across=Math.max(across,Math.abs(x))
            down=Math.max(down,Math.abs(y))
            return [x,y]
        }
        const planes=paper.map(plane => ({ink:plane.ink, points:plane.points.map(xy),
            exposure:plane.exposure, upright:plane.upright, faceLight:plane.faceLight,
            tucked:unified && plane.points.some(p=>p[2]<-.001) && plane.points.every(p=>p[2]<=.001),
            edge:unified && plane.edge ? plane.edge.map(xy) : null,
            crease:unified && plane.crease ? plane.crease.map(xy) : null}))
        const zoom=linkedPaper ? linkedZoom : Math.min(1,(cx-2)/across,(cy-2)/down)
        for (const plane of planes)
            for (const p of plane.points.concat(plane.edge || [],plane.crease || [])) {
                p[0]=cx+p[0]*zoom
                p[1]=cy+p[1]*zoom
            }
        return {opening,paper,planes,zoom}
    }
    readonly property real opening: projection.opening
    readonly property var paper: projection.paper
    // A linked wall can change without shifting the source or its waves.
    readonly property real zoom: linkedPaper ? linkedZoom : projection.zoom
    readonly property var planes: projection.planes
    readonly property var paperGrips: {
        if (!unified) return []
        const cx=width/2, cy=height/2
        const midpoint=edge=>edge.reduce(([x,y],p)=>[x+p[0]/edge.length,y+p[1]/edge.length],[0,0])
        const edges=planes.filter(face=>face.edge).map(face=>midpoint(face.edge))
        if (!edges.length)
            return [{kind:"wing",p:[cx-.92*radiusX,cy],a:Math.PI},
                    {kind:"wing",p:[cx+.92*radiusX,cy],a:0},
                    {kind:"depth",p:[cx,cy-.92*radiusY],a:-Math.PI/2},
                    {kind:"breadth",p:[cx+.41*radiusX,cy+.74*radiusY],a:-Math.PI/2}]
        let options=edges.slice()
        function take(score) {
            options.sort((a,b)=>score(b)-score(a))
            return options.shift()
        }
        const left=take(p=>-p[0]), right=take(p=>p[0])
        const rear=take(p=>-p[1]+.12*Math.abs(p[0]-cx))
        const creases=planes.filter(face=>face.crease).map(face=>midpoint(face.crease))
        creases.sort((a,b)=>b[1]-a[1])
        const breadth=creases.find(p=>[left,right,rear,[sx,sy],[cx,earY]].every(q=>
            Math.hypot(p[0]-q[0],p[1]-q[1])>24)) || creases[0]
        return [{kind:"wing",p:left,a:Math.PI},{kind:"wing",p:right,a:0},
                {kind:"depth",p:rear,a:-Math.PI/2},{kind:"breadth",p:breadth,a:-Math.PI/2}]
    }
    function paperGripAt(x,y) {
        return paperGrips.find(grip=>Math.hypot(x-grip.p[0],y-grip.p[1])<=12)
    }
    readonly property real wallMargin: folded ? Math.max(16,radiusX*.05) : Math.max(24,radiusX*.26)
    readonly property int litFace: separate && !mouse.mode && mouse.hit==="walls" ?
        faceAt(mouse.mouseX,mouse.mouseY) : face
    function planeInk(plane) {
        const name=plane.ink
        const floorInk=keyboardFocus ? (Theme.pencil ? Theme.mix(Theme.floorInk,Theme.light,.38) : Theme.stock) : Theme.floorInk
        if (name==="floor") return floorInk
        const paperInk=tone(name), light=plane.exposure || 0
        // Carry each flap's ink through the bend, even as its hinge turns
        // toward the viewer and the face settles flat again.
        const lift=plane.upright || 0
        const facing=plane.faceLight || 0
        let face
        const loss=six ? 0 : softness
        if (Theme.pencil) {
            face=Theme.mix(paperInk,Theme.floorInk,.60+.14*light)
            if (name==="fold" || name==="shadow") face=Theme.mix(face,Theme.graphite,.12)
            if (name==="soft") face=Theme.mix(face,Theme.graphite,.09)
            const wall=Theme.mix(paperInk,Theme.floorInk,.32+.29*facing)
            face=Theme.mix(face,Theme.mix(wall,Theme.graphite,.19*(1-facing)),lift)
            face=Theme.mix(face,Theme.direct,loss*.27)
        } else {
            const amount=.16*light*(1-lift)+(.44*facing-.04)*lift
            face=Theme.mix(paperInk,amount>0 ? Theme.light : Theme.graphite,Math.abs(amount))
            face=Theme.mix(face,name==="soft" ? "#ba6b6e" : "#753d4f",loss*.4)
        }
        return Theme.mix(face,Theme.light,(separate ? 0 : wallLight)*(Theme.pencil ? .26 : .22))
    }
    readonly property real softness: material
    readonly property color wallInk: six ? Theme.materialInk(soundmap.materials, material) :
                                          Qt.tint(Theme.selected, Qt.rgba(.95,.67,.63,softness))
    function tone(name) {
        return Theme.paper[name==="face" ? "mid" : name==="lip" ? "soft" : name]
    }
    function arc(side,h,start,end,inset=1) {
        const steps=Math.ceil(Math.abs(start-end)*32), points=[]
        for (let i=0;i<=steps;++i) {
            const p=wallPoint(side,start+(end-start)*i/steps,h,inset)
            points.push([p.x,p.y])
        }
        return points
    }
    // The linked returns turn where the walls meet the floor. This rim
    // has no dependency on room size, so its contacts do not reflow on a drag.
    readonly property var linkedFloor: {
        if (!linkedPaper) return []
        const [floor]=Folds.unfold(folds.slice(0,1),span,yaw*rad,0,dimensions)
        return [{ink:"floor",points:floor.points.map(([x,y]) =>
            [width/2+x*radiusX*linkedZoom,height/2-y*radiusY*linkedZoom])}]
    }
    readonly property var contactRim: linkedPaper ? linkedFloor : layers.floor
    readonly property var layers: {
        if (folded) {
            const floor=linkedPaper ? linkedFloor : planes.filter(p=>!p.upright)
            const flaps=planes.slice(1)
            return {back:unified ? flaps.filter(p=>p.tucked).concat(planes.slice(0,1)) : planes.slice(0,1),
                    floor,front:unified ? flaps.filter(p=>!p.tucked) : flaps}
        }
        const floor=[{ink:"floor",points:arc(1,0,0,2*Math.PI)}]
        const front=[]
        for (const side of [-1,1]) {
            front.push({ink:"face",points:arc(side,0,.48,2.5).concat(arc(side,rise,2.5,.48))})
            front.push({ink:"lip",points:arc(side,rise,.48,2.5).concat(arc(side,rise,2.5,.48,lip))})
        }
        return {back:floor,floor:floor,front:front}
    }
    function clipSheet(c, includeRaised=false) {
        c.beginPath()
        c.fillRule=Qt.WindingFill
        for (const plane of (includeRaised && folded ? planes : layers.floor)) Pencil.traceUnion(c,plane.points)
        c.clip()
    }
    // Keep the three raster surfaces allocated through the glide, even
    // on reversal. Picking and glyphs still use the current projection.
    property bool gliding: false
    property size raster
    Binding on raster {
        when: !field.gliding
        value: Qt.size(field.width,field.height)
        restoreMode: Binding.RestoreNone
    }
    component FrameScale: Scale {
        xScale: field.width/Math.max(1,field.raster.width)
        yScale: field.height/Math.max(1,field.raster.height)
    }
    component PaperLayer: Canvas {
        width: field.raster.width
        height: field.raster.height
        transform: FrameScale {}
        id: paperLayer
        opacity: 1-field.unfolding
        visible: opacity>0
        required property bool front
        // Contacts are read when painting. A pointer update can change
        // both the contact and its tint while layout bindings are settling.
        Connections {
            target: field
            function onLayersChanged() {
                if (!field.gliding || field.adjusting || field.sliderMoving || glide.running)
                    paperLayer.requestPaint()
            }
            function onGlidingChanged() { if (!field.gliding) paperLayer.requestPaint() }
            function onCameraChanged() { if (field.gliding) paperLayer.requestPaint() }
            function onContactsChanged() { if (paperLayer.front && field.six && !field.gliding) paperLayer.requestPaint() }
            function onLitFaceChanged() { if (paperLayer.front && field.separate) paperLayer.requestPaint() }
            function onWallLightChanged() { if (paperLayer.front) paperLayer.requestPaint() }
            function onKeyboardFocusChanged() { if (!paperLayer.front) paperLayer.requestPaint() }
            function onSoftnessChanged() { if (paperLayer.front) paperLayer.requestPaint() }
            function onTravelChanged() { if (paperLayer.front) paperLayer.requestPaint() }
        }
        Connections {
            target: Theme
            function onNameChanged() { paperLayer.requestPaint() }
            function onTextureChanged() { if (paperLayer.front) paperLayer.requestPaint() }
            function onFinishChanged() { paperLayer.requestPaint() }
        }
        readonly property string stockMaterials: front && field.six ?
            soundmap.boundaries.slice(6).join(",") : ""
        onStockMaterialsChanged: requestPaint()
        onPaint: {
            if (!visible) return
            const c=getContext("2d")
            c.reset()
            c.scale(width/field.width,height/field.height)
            c.lineJoin="round"
            const scale=Math.max(.83,Math.min(width/920,height/540))
            const planes=front ? field.layers.front : field.layers.back
            for (const plane of planes) {
                const name=plane.ink
                c.beginPath()
                Pencil.trace(c,plane.points)
                c.fillStyle=field.planeInk(plane)
                c.fill()
                if ((front || plane.tucked) && field.six && Theme.texture!=="stock") {
                    const unit=Math.max(.42,field.scaleUnit*field.zoom/250)
                    if (field.separate) {
                        for (let i=0;i<6;i++) {
                            const area=Pencil.region(plane.points,field.contacts,i)
                            if (area.length<3) continue
                            c.save()
                            c.beginPath()
                            Pencil.trace(c,area)
                            c.clip()
                            Pencil.texture(c,plane.points,soundmap.boundaries[6+i],Theme,unit,1)
                            c.restore()
                        }
                    } else Pencil.texture(c,plane.points,field.material,Theme,unit,1)
                    c.beginPath()
                    Pencil.trace(c,plane.points)
                }
                if (!Theme.pencil || name==="floor") continue
                const tone=field.tone(name)
                const retraced=Theme.finish==="retraced"
                if (retraced) {
                    c.strokeStyle=Theme.mix(tone,Theme.graphite,.6)
                    c.lineWidth=1.03*scale
                    c.globalAlpha=.68
                    Pencil.retrace(c,plane.points,scale)
                    c.globalAlpha=1
                    c.beginPath()
                    Pencil.trace(c,plane.points)
                }
                c.strokeStyle=Theme.mix(tone,Theme.graphite,retraced ? .52 : .32)
                c.lineWidth=(retraced ? .95 : .56)*scale
                c.stroke()
            }
            if (front && field.six && Theme.texture==="stock") {
                // Clip the stock to the flaps. The cut edge stays clean
                // and the open sheet remains legible beneath the waves.
                c.save()
                c.beginPath()
                c.fillRule=Qt.WindingFill
                for (const plane of planes) Pencil.traceUnion(c,plane.points)
                c.clip()
                for (let i=0;i<6;i++) {
                    const [x,y]=field.contacts[i]
                    const angle=Math.atan2(y-field.height/2,x-field.width/2)+Math.PI/2
                    const r=Math.max(24,field.scaleUnit*field.zoom*.49)
                    Pencil.stock(c,x,y,r,angle,i,soundmap.boundaries[6+i],Theme.light,Theme.graphite,1)
                }
                c.restore()
            }
            if (front && field.separate) {
                // Keep the six contact patches on the existing paper, including
                // the two height contacts where the projection foreshortens.
                c.beginPath()
                c.fillRule=Qt.WindingFill
                for (const plane of field.layers.floor.concat(planes)) Pencil.traceUnion(c,plane.points)
                c.clip()
                const [x,y]=field.contacts[field.litFace], r=field.scaleUnit*field.zoom*.31
                const tint=c.createRadialGradient(x,y,0,x,y,r)
                tint.addColorStop(0,Theme.light)
                tint.addColorStop(1,"#00000000")
                c.fillStyle=tint
                c.globalAlpha=.17+.27*field.wallLight
                c.fillRect(x-r,y-r,2*r,2*r)
                return
            }
            if (!front || field.travel>=1) return
            // Light crosses the paper both ways from the point of contact.
            c.beginPath()
            for (const plane of planes)
                if (field.folded || plane.ink==="lip") Pencil.trace(c,plane.points)
            c.clip()
            const d=field.travel*2.1
            c.globalAlpha=Math.pow(1-field.travel,1+field.softness*2)*(field.folded ? .5 : .9)
            c.fillStyle=Theme.light
            const h=field.folded ? 0 : field.rise
            for (const side of [-1,1]) {
                for (const center of [mouse.contact-d,mouse.contact+d]) {
                    const a=Math.max(.48,center-.28), b=Math.min(2.5,center+.28)
                    if (a>=b) continue
                    c.beginPath()
                    Pencil.trace(c,field.arc(side,h,a,b,field.folded ? 1.6 : 1)
                                   .concat(field.arc(side,h,b,a,field.folded ? .3 : field.lip)))
                    c.fill()
                }
            }
        }
    }
    PaperLayer { front: false; z: -2 }
    StereoWings {
        id: wings
        anchors.fill: parent
        map: field
        opening: field.unified ? 0 : field.unfolding
    }
    PinchHandler {
        id: pinch
        enabled: field.unified || !field.spatial
        target: null
        property real start
        property bool aborted: false
        onActiveChanged: {
            if (active) {
                mouse.cancel()
                field.forceActiveFocus()
                aborted=false
                start=soundmap.matrix[0]
                soundmap.gesture(true)
            } else soundmap.gesture(false)
        }
        onActiveScaleChanged: if (active && !aborted)
            soundmap.setMatrix(0, Math.max(0,Math.min(2,start+(activeScale-1)*Math.max(.5,start))))
    }
    Wavefronts {
        width: field.raster.width
        height: field.raster.height
        transform: FrameScale {}
        controller: soundmap
        motion: field.waveMotion
        map: field
    }
    // Ink crosses the flat folds, but stays behind unfolded paper.
    PaperLayer { front: true; z: field.folded ? -1 : 0 }
    // Compress after turning the diamond, about the same point used
    // for picking. The outline and the moving fill share this transform.
    component GripProjection: Matrix4x4 {
        required property real size
        required property bool diamond
        readonly property real c: diamond ? Math.SQRT1_2 : 1
        readonly property real s: diamond ? Math.SQRT1_2 : 0
        readonly property real h: field.gripDepth
        matrix: Qt.matrix4x4(c, -s, 0, size/2*(1-c+s),
                             h*s, h*c, 0, size/2*(1-h*(s+c)),
                             0, 0, 1, 0, 0, 0, 0, 1)
    }
    Repeater {
        id: paperMarks
        model: field.paperGrips.length
        Rectangle {
            required property int index
            readonly property var modelData: field.paperGrips[index] || {kind:"",p:[0,0]}
            objectName: "paperGrip"+index
            x: modelData.p[0]-width/2
            y: modelData.p[1]-height/2
            width: 8; height: 8
            readonly property bool diamond: true
            transform: GripProjection { size: 8; diamond: true }
            readonly property bool lit: field.focusPart===modelData.kind
            color: "transparent"
            border.color: modelData.kind==="depth" ? Theme.placementInk : Theme.widthInk
            opacity: (lit ? 1 : .62)*(1-field.quiet)
        }
    }
    property bool depthPointed: false
    property bool breadthPointed: false
    // Height is measured to the projection on the floor. Leave the emitter clear.
    Item {
        opacity: 1-.77*field.quiet
        visible: field.spatial && Math.abs(field.sy-field.floorY)>12
        x: field.sx
        y: field.floorY
        rotation: field.sy>field.floorY ? 180 : 0
        Rectangle {
            objectName: "heightStem"
            width: 1 + 2 * field.sourceLight; x: -width/2
            height: Math.max(0,Math.abs(field.sy-field.floorY)-(emitter.separation < 19 ? 24 : 10))
            y: -height
            color: emitter.sourceInk
        }
        Canvas {
            objectName: "heightFoot"
            width: 19 + 5 * field.sourceLight
            height: Math.max(5,width*Math.sin(field.pitch))
            opacity: Math.min(1,(Math.abs(field.sy-field.floorY)-12)/16)
            x: -width/2; y: -height/2
            property color ink: emitter.sourceInk
            onInkChanged: requestPaint()
            onPaint: {
                const c=getContext("2d")
                c.reset()
                for (const side of [-1,1]) {
                    c.beginPath()
                    Pencil.trace(c,[[0,height/2],[width,height/2],[width/2,side<0 ? 0 : height]])
                    c.fillStyle=ink
                    c.globalAlpha=side<0 ? .55 : 1
                    c.fill()
                }
            }
        }
    }
    WidthHandles {
        id: grips
        onLayoutPoseChanged: field.queueLayout(true)
        onDepthChanged: field.queueLayout(true)
        onRearwardChanged: field.queueLayout(true)
        onVisibleChanged: field.queueLayout(true)
        objectName: "widthHandles"
        visible: field.combined
        opacity: 1-.77*field.quiet
        field: field
        earRadius: (Theme.pencil ? 28 : 20)*listener.across
        depth: listener.depth
        // During placement the hidden grips and rim targets cannot take
        // the pointer. Keep their layout still until release or cancellation.
        readonly property var layoutPose: mouse.mode==="source" || mouse.mode==="height" ?
            mouse.pressPose : ({source:Qt.point(field.sx,field.sy), bearing:emitter.heading,
                                sheetAngle:emitter.sheetAngle, scale:emitter.sizeFactor, separation:emitter.separation})
        source: layoutPose.source
        bearing: layoutPose.bearing
        sheetAngle: layoutPose.sheetAngle
        triangleScale: layoutPose.scale
        separation: layoutPose.separation
        // In a short projection the order square sits beside the pair.
        // Reveal it from the midpoint and on the way to its actual handle.
        previewBeside: visible && !field.quiet && !mouse.pressed && !field.widthDragging &&
                       mouse.containsMouse && besideOrder(mouse.mouseX,mouse.mouseY)
        // Preview from the visible mark before the hand reaches a grip.
        // Keep picking independent: the centres still move the source or
        // change focus, and a held drag always owns the visible squares.
        activePart: {
            if (field.adjusting) return field.adjusting
            if (mouse.pressed || field.quiet) return ""
            if (field.widthRow) return field.widthRow
            if (mouse.hit==="source") return "spread"
            if (mouse.hit==="focus" || field.unified && mouse.hit==="listen" || field.listenerPointed) return "focus"
            if (mouse.widthPart(mouse.hit)) return mouse.hit
            if (visible && mouse.containsMouse) return approach(mouse.mouseX,mouse.mouseY)
            return stepHold.running ? stepHold.part : ""
        }
    }
    // One receiver belongs to the searchlight. These two serve every
    // pair on the sheet. A preview shows the construction in outline;
    // only a specific grip or its row calls for a fill.
    property bool focusAvailable: true
    readonly property string focusPart: {
        if (!focusAvailable || quiet || !combined) return ""
        if (pinch.active) return "wing"
        if (mouse.mode) return mouse.mode
        if (mouse.pressed) return ""
        if (widthRow) return widthRow
        if (mouse.containsMouse) return mouse.hit
        if (listenerPointed) return "focus"
        if (wingPointed) return "wing"
        if (depthPointed) return "depth"
        if (breadthPointed) return "breadth"
        return grips.activePart
    }
    function focusTarget(part, side) {
        if (part==="wing") return paperMarks.itemAt(side)
        if (part==="depth" || part==="breadth")
            return side ? null : paperMarks.itemAt(part==="depth" ? 2 : 3)
        return grips.target(part,side)
    }
    Repeater {
        model: 2
        Rectangle {
            required property int index
            id: fill
            objectName: "mapFocus"+index
            readonly property Item mark: field.focusTarget(field.focusPart,index)
            readonly property bool engaged: !!mark && mark.visible
            // Keep the hit geometry still. Reversing a transfer starts at
            // the square's current location. A press catches it immediately.
            property point position: Qt.point(0,0)
            readonly property point goal: engaged ?
                Qt.point(mark.x+mark.width/2,mark.y+mark.height/2) : Qt.point(0,0)
            // Visibility can drop briefly while the next outline takes over.
            // The fill still has a position until it has fully withdrawn.
            property Item previous
            function follow() {
                const transfer = travel.running || previous!==mark
                travel.stop()
                previous=engaged ? mark : null
                if (!engaged) return
                if (transfer && presence>0 && field.motion && !field.adjusting && !field.widthDragging) {
                    travel.to=goal
                    travel.start()
                } else position=goal
            }
            onGoalChanged: follow()
            property Item outline
            onMarkChanged: if (mark) outline=mark
            Connections {
                target: field
                function onAdjustingChanged() { if (field.adjusting) follow() }
                function onWidthDraggingChanged() { if (field.widthDragging) follow() }
                function onMotionChanged() { if (!field.motion) follow() }
            }
            FocusGlide {
                id: travel
                target: fill
                property: "position"
            }
            // Withdraw into the outline without leaving a fading copy
            // behind when the same receiver is called elsewhere.
            property real presence: engaged ? 1 : 0
            scale: field.adjusting || field.widthDragging || !field.motion ? (engaged ? 1 : 0) : presence
            Behavior on presence {
                enabled: field.motion && field.focusAvailable
                onEnabledChanged: if (!enabled) draw.complete()
                NumberAnimation { id: draw; duration: 90; easing.type: Easing.OutCubic }
            }
            visible: field.focusAvailable && scale>0 && !!outline
            x: position.x-width/2; y: position.y-height/2
            width: outline ? outline.width : 6; height: width
            transform: GripProjection { size: fill.width; diamond: !!fill.outline && !!fill.outline.diamond }
            color: outline ? outline.border.color : "transparent"
        }
    }
    Listener {
        id: listener
        objectName: "listener"
        heading: field.yaw*field.rad
        foreshortening: field.glyphDepth
        emphasis: field.listenerLight
        anchors.centerIn: parent
        anchors.verticalCenterOffset: field.earY-field.height/2
        rotation: field.forward/field.rad
        opacity: 1-.77*field.quiet
    }
    Bearing {
        id: emitter
        objectName: "fieldPair"
        opacity: 1-.77*field.quiet
        emphasis: field.sourceLight
        foreshortening: field.glyphDepth
        sourceX: field.sx
        sourceY: field.sy
        targetX: width/2
        targetY: field.earY
        coincidentAngle: field.az+Math.PI/2
        // Leave the crescent readable when elevation projects the two together.
        sizeFactor: Theme.pencil ? Math.min(1+separation/40,Math.max(1.3,Math.min(2.25,field.scaleUnit/110))) : 1
        sourceInk: Theme.pencil ? Theme.mix(Theme.direct,Theme.accent,.54*field.sourceLight) :
                   Qt.tint(Theme.mix(Theme.accent,Theme.light,field.sourceLight),
                           Qt.rgba(.78,.37,.14,.68*Math.max(0,Math.min(1,(28-separation)/10))))
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        property bool fine: false
        property string mode: ""
        property var origin
        property var pressContacts
        property var pressPose
        property real contact: 1.5
        property bool moved: false
        property bool lastPressDragged: false
        property bool wallScrolled: false
        // A roll during a hold works on the held thing alone. The hand may slip.
        property bool rolled: false
        function nearestWall(x,y) {
            let best=Infinity, angle=0
            if (field.folded) {
                for (const plane of field.planes)
                    if (plane.ink!=="floor") best=Math.min(best,Folds.distance(plane.points,x,y))
                const a=field.yaw*field.rad, p=(x-width/2)/field.radiusX, q=(height/2-y)/field.radiusY
                const across=(p*Math.cos(a)-q*Math.sin(a))/field.span, along=p*Math.sin(a)+q*Math.cos(a)
                return {distance:best, angle:clamp(Math.atan2(Math.abs(across),along),.48,2.5)}
            }
            for (const side of [-1,1]) {
                for (let i=0;i<=64;i++) {
                    const t=.48+i*2.02/64
                    const p=field.wallPoint(side,t,0)
                    const distance=Math.hypot(p.x-x,Math.max(0,y-p.y,p.y-field.rise-y))
                    if (distance<best) { best=distance; angle=t }
                }
            }
            return {distance:best, angle:angle}
        }
        function targetAt(x,y) {
            // Over the listener the source keeps its triangle and the nearer
            // centre takes the rest, so the visible crescent is never swallowed.
            const toSource=Math.hypot(x-field.sx,y-field.sy), toListener=Math.hypot(x-width/2,y-height/2)
            const listener=field.spatial && toListener<26
            if (field.unified) {
                if (toSource<10) return grips.sourceCorner(x,y) ? "spread" : "source"
                if (listener && toListener<22) return "listen"
                const paper=field.paperGripAt(x,y)
                if (paper) return paper.kind
            }
            const grip=field.combined && grips.pick(x,y)
            if (grip) return grip.kind
            if (toSource<30 && (!listener || toSource<10 || toSource<toListener)) return "source"
            if (!field.spatial && Math.hypot(x-width/2,y-field.earY)<Math.min(26,height*.12)) return "listen"
            if (!field.spatial && wings.atEdge(x,y)) return "wing"
            if (listener) return "focus"
            if ((field.six && field.nearContact(x,y)) || !field.spatial || nearestWall(x,y).distance<field.wallMargin) return "walls"
            return "orbit"
        }
        readonly property string hit: mode || (containsMouse ? targetAt(mouseX,mouseY) : "")
        // Things take an open hand, the crescent only moves up and down and
        // the open floor turns the view. A hold closes the hand.
        cursorShape: {
            if (pressed && mode) return Qt.ClosedHandCursor
            if (hit==="orbit") return Qt.SizeAllCursor
            if (hit!=="focus") return Qt.OpenHandCursor
            if (field.combined && Math.abs(Math.cos(grips.rearward))>.7) return Qt.SizeHorCursor
            return Qt.SizeVerCursor
        }
        // The wheel works on what is under the pointer, or on what is held.
        function widthPart(target) {
            return target==="spread" || target==="stereo" || target==="order"
        }
        function paperPart(target) {
            return field.unified && ["depth","breadth","wing"].includes(target)
        }
        function imageAmount(target) {
            return target==="depth" ? soundmap.placementAmount :
                   target==="breadth" ? soundmap.breadth : soundmap.matrix[0]/2
        }
        function setImageAmount(target, amount) {
            const n=clamp(amount,0,1)
            if (target==="depth") soundmap.setPlacementAmount(n)
            else if (target==="breadth") soundmap.setMap(n,soundmap.room)
            else soundmap.setMatrix(0,2*n)
        }
        function setWidth(target, amount, direct=false) {
            const value=clamp(amount,0,1)
            if (target==="spread") soundmap.setEmitterAngle(direct ? value*180 : Math.round(value*180))
            else if (target==="stereo") soundmap.setStereoWidth(direct ? value : Math.round(value*field.stereoScale)/field.stereoScale)
            else soundmap.setWidthOrder(direct ? value : Math.round(value*100)/100)
        }
        function roll(target, steps, slow) {
            if (paperPart(target)) {
                setImageAmount(target,imageAmount(target)+steps*(slow ? .01 : .03))
                return
            }
            if (widthPart(target)) {
                const value=target==="spread" ? soundmap.emitterAngle/180 :
                            target==="stereo" ? soundmap.stereoWidth : soundmap.widthOrder
                field.widthStep(target)
                setWidth(target,value+steps*(slow ? 1 : 3)/(target==="spread" ? 180 : target==="stereo" ? field.stereoScale : 100))
                return
            }
            if (target==="walls") {
                const next=Math.round(field.material*100)+steps*(slow ? 1 : 5)
                field.setMaterial(clamp(next,0,100)/100)
            } else if (target==="focus") {
                soundmap.setFocus(clamp(Math.round(soundmap.focus*100)+steps*(slow ? 1 : 2),0,100)/100)
            } else if (!field.spatial) {
                soundmap.setScene(soundmap.cutoff,clamp(Math.round(soundmap.position*100)+steps*(slow ? 1 : 2),-100,100)/100)
            } else soundmap.setPlacement(1,clamp(soundmap.placement[1]+steps*(slow ? 1 : 3),-90,90))
        }
        onWheel: event => {
            event.accepted=true
            if (!event.angleDelta.y || (pressed && !mode) || mode==="cutoff" || mode==="reflections") return
            if (mode==="listen" || (!field.unified && mode==="wing")) return
            const held=mode==="softness" ? "walls" : mode==="height" ? "source" : mode
            let target=held || targetAt(event.x,event.y)
            if (target==="listen" && !field.unified) return
            if (target==="listen") target="focus"
            if (!field.unified && target==="wing") target="walls"
            // A moving drag keeps the wheel off its own values. Wall softness
            // is apart from breadth and room, so it may change mid-stroke.
            // A hand resting within a few pixels of its press is still holding.
            const still=!moved || Math.hypot(event.x-origin.x,event.y-origin.y)<4
            if (held && !still && target!=="walls") return
            // Half a detent never carries over to a different control.
            if (!held && target==="walls" && field.separate) field.face=field.faceAt(event.x,event.y)
            const key=held ? "held" : target==="walls" ? target+field.face : target
            if (held==="walls") wallScrolled=true
            if (key!==wheelTarget) { wheelRemainder=0; wheelTarget=key }
            wheelRemainder+=event.angleDelta.y
            const steps=Math.trunc(wheelRemainder/120)
            wheelRemainder-=steps*120
            if (!steps) return
            if (held && still && !rolled) {
                // Roll before dragging to work on the thing alone. A small
                // mouse slip while turning the wheel then leaves the rest still,
                // and whatever the slip already moved goes back to the press.
                if (moved) undoSlip()
                rolled=true
                if (target==="walls") mode="softness"
                else if (target==="focus") mode="focus"
                else if (field.spatial && !widthPart(target) && !paperPart(target)) {
                    if (mode==="orbit") soundmap.gesture(true)
                    mode="height"
                }
            }
            roll(target,steps,held && fine)
        }
        property real wheelRemainder: 0
        property string wheelTarget: ""
        onExited: { wheelRemainder=0; wheelTarget="" }
        // Double-click puts the thing under the pointer back to its default.
        // The second press already began a drag. Undo it, then restore once.
        onDoubleClicked: event => {
            if (event.button===Qt.MiddleButton) return
            if (mode==="listen") { event.accepted=false; return }
            if (lastPressDragged) { event.accepted=false; return }
            // Deliver the second press too, so rapid clicks step through
            // the materials without resetting the surface between them.
            if (field.six && event.button===Qt.LeftButton && targetAt(event.x,event.y)==="walls") {
                event.accepted=false
                return
            }
            // An untouched press holds no edit, so ending it renders nothing.
            if (mode && (moved || rolled)) cancel()
            else if (mode) {
                if (mode!=="orbit") soundmap.gesture(false)
                ripple.complete()
                mode=""
            }
            const target=targetAt(event.x,event.y)
            if (target==="wing") soundmap.setMatrix(0,1)
            else if (target==="depth") soundmap.setPlacementAmount(1)
            else if (target==="breadth") soundmap.setMap(0,soundmap.room)
            else if (target==="spread") soundmap.restore(["emitter_angle"])
            else if (target==="stereo") soundmap.restore(["stereo_width"])
            else if (target==="order") soundmap.restore(["width_order"])
            else if (target==="orbit") field.resetView()
            else if (target==="source") soundmap.restore(soundmap.microRoom ? ["azimuth","elevation"] : field.spatial ? ["azimuth","elevation","distance"] : ["position"])
            else if (target==="focus") soundmap.restore(["focus"])
            else if (field.six) soundmap.editWall(field.face,5,soundmap.microRoom ? .75 : 0)
            else soundmap.restore(["breadth","room","softness"])
        }
        function clamp(v,a,b) { return Math.max(a,Math.min(b,v)) }
        function wrap(deg) { return ((deg+180)%360+360)%360-180 }
        function dragLinkedSource(dx,dy) {
            // Invert the fixed orbit about its elevated centre. Keep the
            // original grab offset even on loops well outside the orbit.
            // Near a pole retain a small virtual circle to steer by.
            const r=field.scaleUnit*field.zoom*field.reach*Math.max(.18,Math.cos(field.el))
            const x=r*Math.sin(origin.az)+dx/field.aspect
            const y=r*Math.cos(origin.az)-dy/Math.sin(field.pitch)
            if (Math.hypot(x,y)<3) return
            const bearing=Math.atan2(x,y)/field.rad
            const delta=wrap(bearing-origin.lastBearing)
            origin.lastBearing=bearing
            origin.turn+=delta*(fine ? .25 : 1)
            const angle=Math.abs(wrap(origin.turn))<1e-7 ? origin.angle : wrap(origin.angle+origin.turn)
            soundmap.placeSource(angle,origin.distance)
        }
        function dragSource(dx, dy) {
            // Undo the same projection that draws sx and sy. Elevation
            // shifts the projected centre in proportion to distance.
            // Bound the inverse only near edge-on views and the poles.
            const radius = field.scaleUnit * field.zoom
            const horizontal = Math.max(.55, Math.cos(field.el))
            const vertical = Math.max(.45, Math.sin(field.pitch)*horizontal)
            const lift = Math.cos(field.pitch)*Math.sin(field.el)
            // Where the projection folds over itself, use the floor
            // direction as a stable handle instead of dividing by zero.
            const offset = clamp(lift/vertical, -.65, .65) *
                           Math.min(1, Math.cos(field.el)/.55, Math.sin(field.pitch)/.45)
            const k = 1-offset*offset
            const u = (dx-origin.lastX)/(field.radiusX*field.zoom*horizontal)
            const v = (dy-origin.lastY)/(radius*vertical)
            // A sparse pointer event can cross the whole inner circle.
            // Advance in short pieces so an inward stroke stops at 1 m
            // instead of flipping the bearing through the listener.
            const steps = Math.max(1, Math.ceil(Math.hypot(u,v)/.1))
            let az = origin.az, r = origin.reach
            for (let i=0; i<steps; i++) {
                const x = r*Math.sin(az) + u/steps
                const y = r*(Math.cos(az)+offset) - v/steps
                // x = r sin(a), y = r (cos(a) + offset). Take the positive root.
                const length = (Math.hypot(Math.sqrt(k)*x, y)-offset*y)/k
                az = Math.atan2(x, y-offset*length)
                r = clamp(length, field.nearRadius, field.farRadius)
            }
            // Rebase at the audible position. Reversing at either stop
            // responds to the first pixel, even after a long overshoot.
            origin.az = az
            origin.reach = r
            origin.lastX = dx
            origin.lastY = dy
            const angle = wrap(az/field.rad-origin.yaw)
            const distance = Math.exp((r-field.nearRadius)/field.logScale)
            const atStart = Math.abs(wrap(angle-origin.angle)) < 1e-7 && Math.abs(distance-origin.distance) < 1e-7
            if (atStart) soundmap.placeSource(origin.angle,origin.distance)
            else soundmap.placeSource(angle, distance)
        }
        onPressed: event => {
            if (mode || event.buttons!==event.button) { cancel(); return }
            const middle=event.button===Qt.MiddleButton
            if (middle && !field.spatial) return
            fine = event.button === Qt.RightButton
            moved = rolled = wallScrolled = false
            wheelRemainder = 0; wheelTarget = ""
            // Save the requested destination before stopping a partial turn.
            const next = field.nextView
            glide.stop()
            field.forceActiveFocus()
            field.keyboardFocus=false
            pressContacts = field.contacts
            pressPose = grips.layoutPose
            mode = middle ? "orbit" :
                   (event.modifiers & Qt.AltModifier) ? "cutoff" :
                   field.spatial && (event.modifiers & Qt.ControlModifier) ? "focus" :
                   field.spatial && (event.modifiers & Qt.ShiftModifier) ? "height" : targetAt(event.x,event.y)
            if (mode==="listen") {
                if (event.button===Qt.RightButton && field.unified) soundmap.latchMono(!soundmap.monoLatched)
                else soundmap.setMono(true)
                return
            }
            if (mode==="walls" && field.separate) field.face=field.faceAt(event.x,event.y)
            const grip=field.combined && grips.pick(event.x,event.y)
            const square=grip && grip.kind===mode
            // The shortcut is a relative vertical gesture. The crescent
            // itself follows the rear square's projected direction.
            const focusAxis=field.combined && !(event.modifiers & Qt.ControlModifier) ? grips.rearward : -Math.PI/2
            // Pulling a wall away from the listener widens the room on either side.
            origin = {x:event.x,y:event.y, nextView:next, lastX:0,lastY:0, yaw:field.yaw,tilt:field.tilt, az:field.az,reach:field.reach,
                      lastBearing:field.az/field.rad, turn:0,
                      grip:square && widthPart(mode) ? grip : null,
                      direction:mode==="focus" ? focusAxis : square ? grip.a : 0,
                      bearing:Math.atan2(event.y-height/2,event.x-width/2),
                      wall:field.wallDistance, outward:event.x<width/2 ? -1 : 1,
                      angle:soundmap.placement[0],distance:soundmap.placement[2],
                      focus:soundmap.focus, cutoff:soundmap.cutoff, el:soundmap.placement[1],
                      pan:soundmap.position, breadth:soundmap.breadth,room:soundmap.room}
            // A square uses its own track. The painted anchors and fine
            // drags can still use the saved span for relative movement.
            if (origin.grip || mode==="focus") {
                const direct=square && !(event.modifiers & Qt.ControlModifier) &&
                    (mode==="order" || Math.hypot(event.x-grip.p.x,event.y-grip.p.y)<10)
                const travel=origin.grip ? grip.travel : direct ? grips.apex.travel : 300
                const span=(!direct || fine) && field.dragSpan ? field.dragSpan : travel
                origin.axis=Travel.stroke(origin.grip ? grip.amount : origin.focus,span,fine)
            } else {
                const calibrated=field.dragSpan
                const stroke = (start,span) => Travel.stroke(start,calibrated || span,fine)
                if (paperPart(mode)) {
                    const paper=field.paperGripAt(event.x,event.y)
                    origin.direction=paper.a
                    origin.imageAmount=imageAmount(mode)
                    origin.axis=stroke(origin.imageAmount,clamp(field.scaleUnit,112,230))
                } else if (mode==="wing") origin.axis=stroke(soundmap.matrix[0]/2,Math.max(110,width*.32))
                else if (mode==="height") origin.axis=stroke((origin.el+90)/180,clamp(height,360,620))
                else if (mode==="cutoff") {
                    const start=origin.cutoff ? 8+160*Math.log10(origin.cutoff/20) : 0
                    origin.axis=calibrated ? stroke(Travel.cutoffPosition(origin.cutoff,20000),488) : stroke(start/488,488)
                    origin.calibratedCutoff=!!calibrated
                } else if (mode==="walls" && field.six) {
                    const range=soundmap.maxWallDistance-1
                    origin.axis=stroke((origin.wall-1)/range,32*range)
                    origin.level=stroke((soundmap.reflectionDb+25)/45,360)
                    origin.radius=Math.hypot(event.x-width/2,event.y-height/2)
                    origin.last=origin.bearing
                    origin.travel=0
                } else if (mode==="walls") {
                    origin.axis=stroke(origin.breadth,clamp(width*.57,320,520))
                    origin.vertical=stroke(origin.room,clamp(height*.68,240,360))
                } else if (mode==="source" && !field.spatial) {
                    origin.axis=stroke((origin.pan+1)/2,2*Math.max(175,field.radiusX*.86*field.zoom))
                }
            }
            if (mode !== "orbit") soundmap.gesture(true)
            if (mode==="walls" && field.spatial && field.motion) {
                contact=nearestWall(event.x,event.y).angle
                ripple.restart()
            }
        }
        onPositionChanged: event => {
            field.keyboardFocus=false
            if (!pressed || !mode || rolled || mode==="listen") return
            const gain=fine && !origin.axis ? .25 : 1
            const dx=(event.x-origin.x)*gain, dy=(event.y-origin.y)*gain
            // Lock the first deliberate direction. A turn can then follow
            // the whole rim without changing the size or cycling material.
            if (!moved && mode==="walls" && field.six) {
                if (Math.hypot(dx,dy)<3) return
                const along=dy*Math.cos(origin.bearing)-dx*Math.sin(origin.bearing)
                const across=dx*Math.cos(origin.bearing)+dy*Math.sin(origin.bearing)
                if (Math.abs(along)>Math.abs(across)) mode="reflections"
            }
            if (!moved && event.buttons===Qt.MiddleButton && Math.hypot(dx,dy)<3) return
            moved=true
            if (origin.grip || mode==="focus") {
                const along=dx*Math.cos(origin.direction)+dy*Math.sin(origin.direction)
                const amount=origin.axis(Math.abs(along)<1e-9 ? 0 : along)
                if (origin.grip) setWidth(mode,amount,true)
                else soundmap.setFocus(amount)
            } else if (paperPart(mode)) {
                setImageAmount(mode,origin.axis(dx*Math.cos(origin.direction)+dy*Math.sin(origin.direction)))
            } else if (mode==="wing") {
                soundmap.setMatrix(0,2*origin.axis(dx*origin.outward))
            } else if (mode==="orbit") {
                field.camera=Qt.point(dx ? wrap(origin.yaw+dx*.55) : origin.yaw,
                                      clamp(origin.tilt-dy*.35,12,90))
            } else if (mode==="cutoff") {
                const amount=origin.axis(-dy)
                if (origin.calibratedCutoff) {
                    soundmap.setScene(Travel.cutoffAt(amount,20000),soundmap.position)
                } else {
                    const n=amount*488
                    soundmap.setScene(n<4 ? 0 : Math.round(20*Math.pow(10,Math.max(0,n-8)/160)),soundmap.position)
                }
            } else if (mode==="reflections") {
                const angle=Math.atan2(event.y-height/2,event.x-width/2)
                const delta=angle-origin.last
                origin.travel+=origin.radius*Math.atan2(Math.sin(delta),Math.cos(delta))
                origin.last=angle
                soundmap.setReflectionDb(Math.round(origin.level(origin.travel)*450-250)/10)
            } else if (mode==="walls") {
                if (field.six) {
                    const delta=dx*Math.cos(origin.bearing)+dy*Math.sin(origin.bearing)
                    const metres=1+origin.axis(delta)*(soundmap.maxWallDistance-1)
                    soundmap.editWall(field.face,clamp(Math.round(metres*100)/100,1,soundmap.maxWallDistance),field.material)
                } else soundmap.setMap(origin.axis(origin.outward*dx),origin.vertical(-dy))
            } else if (mode==="height") {
                soundmap.setPlacement(1,Math.round(origin.axis(-dy)*180-90))
            } else if (!field.spatial) {
                soundmap.setScene(soundmap.cutoff,2*origin.axis(dx)-1)
            } else if (soundmap.microRoom) {
                dragLinkedSource(event.x-origin.x,event.y-origin.y)
            } else {
                dragSource(dx, dy)
            }
        }
        function undoSlip() {
            if (origin.grip) setWidth(mode,origin.grip.amount,true)
            else if (paperPart(mode)) setImageAmount(mode,origin.imageAmount)
            else if (mode==="orbit") field.camera=Qt.point(origin.yaw,origin.tilt)
            else if (mode==="walls" && field.six) soundmap.editWall(field.face,origin.wall,field.material)
            else if (mode==="walls") soundmap.setMap(origin.breadth,origin.room)
            else if (mode==="focus") soundmap.setFocus(origin.focus)
            else if (mode==="height") soundmap.setPlacement(1,origin.el)
            else if (mode==="source" && !field.spatial) soundmap.setScene(soundmap.cutoff,origin.pan)
            else if (mode==="source") soundmap.placeSource(origin.angle,origin.distance)
        }
        function cancel() {
            if (!mode) return
            if (mode==="listen") { soundmap.setMono(false); mode=""; return }
            if (mode==="orbit") field.camera=Qt.point(origin.yaw,origin.tilt)
            else soundmap.cancelGesture()
            ripple.complete()
            mode=""
        }
        onReleased: event => {
            lastPressDragged=moved || rolled
            if (!mode) return
            if (mode==="listen") { soundmap.setMono(false); mode=""; return }
            if (mode==="walls" && field.six && !moved && !wallScrolled && event.button===Qt.LeftButton
                    && Math.hypot(event.x-origin.x,event.y-origin.y)<3) field.nextMaterial()
            if (mode!=="orbit") soundmap.gesture(false)
            else if (!moved && event.button===Qt.MiddleButton) field.changeView(origin.nextView)
            mode=""
        }
        onCanceled: cancel()
    }
}
