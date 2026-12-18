.pragma library

// One cut blank per map. Walk the stationary face clockwise (+y away).
// Each entry gives a hinge start, the outer cut, stock and optional
// return crease. The next start closes the hinge. Empty cuts leave a
// working edge of the floor exposed.
const forms={
    sleeve: {
        reach:.575,
        edges:[
            [[-.73,.78],[[-.42,.97],[.44,.97]],"rose","right"],
            [[.73,.78],[[1,.63],[1,-.39]],"mid","pleat"],
            [[.73,-.78],[[.42,-.97],[-.44,-.97]],"shadow","right"],
            [[-.73,-.78],[[-1,-.63],[-1,.39]],"mauve","pleat"]
        ]
    },
    pocket: {
        reach:.62,
        edges:[
            [[-.8,.56],[[-.49,.99],[.43,.99]],"mauve","pleat"],
            [[.8,.82],[[1,.31],[.99,-.21]],"mid","left"],
            [[.8,-.48],[[.56,-.93]],"rose"],
            [[-.02,-.91],[[-.63,-.84]],"fold"],
            [[-.8,-.48],[[-1,-.21],[-1,.34]],"mauve","right"]
        ]
    },
    pinwheel: {
        reach:.575,
        edges:[
            [[-.69,.8],[[-.19,1.03],[1.06,1.08]],"mid","left"],
            [[.8,.69],[[1.03,.19],[1.08,-1.06]],"rose","left"],
            [[.69,-.8],[[.19,-1.03],[-1.06,-1.08]],"fold","left"],
            [[-.8,-.69],[[-1.03,-.19],[-1.08,1.06]],"mauve","left"]
        ]
    },
    crossing: {
        reach:.585,
        edges:[
            [[-.32,.76],[]],
            [[.32,.76],[[.73,.99],[.99,.73]],"mauve","right"],
            [[.76,.32],[[.89,0]],"shadow"],
            [[.76,-.32],[[.99,-.73],[.73,-.99]],"fold","left"],
            [[.32,-.76],[]],
            [[-.32,-.76],[[-.73,-.99],[-.99,-.73]],"mid","right"],
            [[-.76,-.32],[[-.89,0]],"shadow"],
            [[-.76,.32],[[-.99,.73],[-.73,.99]],"rose","left"]
        ]
    }
}
const names=Object.keys(forms)

// The first point is a fixed hinge endpoint. Following that are the
// outward cut and its stock. The next entry closes the floor hinge.
const linkedCuts={
    sleeve:[
        [[-.56,.76],[[-.44,.94],[.47,.94]],"rose",.56],
        [[.56,.76],[[1.07,.64],[1.07,-.64]],"mid",.36],
        [[.56,-.76],[[.44,-.94],[-.47,-.94]],"shadow",.56],
        [[-.56,-.76],[[-1.07,-.64],[-1.07,.64]],"mauve",.36]
    ],
    pocket:[
        [[-.58,.56],[[-.53,1.05],[.56,1.02]],"mauve",.43],
        [[.64,.71],[[1.05,.38],[.96,-.36]],"mid",.53],
        [[.64,-.42],[[.55,-.86]],"rose"],
        [[-.04,-.77],[[-.56,-.87]],"fold"],
        [[-.64,-.43],[[-.99,-.30],[-.96,.36]],"mauve",.53]
    ],
    crossing:[
        [[-.33,.68],[]],
        [[.33,.68],[[.69,1.01],[1.01,.69]],"mauve",.53],
        [[.68,.33],[[.83,0]],"shadow"],
        [[.68,-.33],[[1.01,-.69],[.69,-1.01]],"fold",.53],
        [[.33,-.68],[]],
        [[-.33,-.68],[[-.69,-1.01],[-1.01,-.69]],"mid",.53],
        [[-.68,-.33],[[-.83,0]],"shadow"],
        [[-.68,.33],[[-1.01,.69],[-.69,1.01]],"rose",.53]
    ],
    pinwheel:[
        [[-.55,.67],[[-.38,.96],[.90,1.06]],"mid",.47],
        [[.67,.55],[[.96,.38],[1.06,-.90]],"rose",.47],
        [[.55,-.67],[[.38,-.96],[-.90,-1.06]],"fold",.47],
        [[-.67,-.55],[[-.96,-.38],[-1.06,.90]],"mauve",.47]
    ]
}

function linkedOutline(name) {
    const edges=linkedCuts[name], floor=edges.map(edge=>edge[0]), panels=[], openings=[]
    for (let i=0;i<edges.length;i++) {
        const [a,cut,ink,returnAt]=edges[i], b=floor[(i+1)%floor.length]
        if (!cut.length) {
            openings.push(i)
            continue
        }
        if (!returnAt) {
            panels.push({ink,points:[a,...cut,b]})
            continue
        }
        // The second crease is parallel to the root. Both ends meet the
        // same cut in material coordinates, even on a skewed blade.
        const axis=hinge(a,b)
        const depths=cut.map(p=>(p[0]-a[0])*axis.x+(p[1]-a[1])*axis.z)
        const crease=returnAt*Math.min(...depths)
        const left=along(a,cut[0],crease/depths[0])
        const last=cut.length-1, right=along(b,cut[last],crease/depths[last])
        panels.push({ink,points:[a,left,right,b],tip:{index:1,points:cut}})
    }
    return [{ink:"floor",points:floor,openings},...panels]
}

function along(a,b,t) {
    return [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]
}

// Frame a linked room by the fixed cut, independent of crease positions.
// Ratios are the space available in units of the projected floor radii.
function flatFit(name,span,yaw,halfWidth,halfHeight) {
    const ca=Math.cos(yaw), sa=Math.sin(yaw)
    let across=0, down=0
    for (const [start,cut] of linkedCuts[name]) {
        for (const [u,v] of [start,...cut]) {
            across=Math.max(across,Math.abs(u*span*ca+v*sa))
            down=Math.max(down,Math.abs(v*ca-u*span*sa))
        }
    }
    // Reserve the small extra projection of raised stock at oblique
    // angles. Its frame must not breathe as the folds turn.
    return .95*Math.min(1,halfWidth/across,halfHeight/down)
}

// As room falls, move the root crease toward the cut. The exposed
// strip belongs to the floor. Each child is hinged to a full parent edge.
function outline(name,room) {
    const edges=forms[name].edges, floor=[], panels=[]
    for (let i=0;i<edges.length;i++) {
        const [start,cut,ink,crease]=edges[i]
        const end=edges[(i+1)%edges.length][0]
        floor.push(start)
        if (!cut.length) continue
        const p=cut[0], q=cut[cut.length-1]
        const a=room===1 ? start : along(p,start,room)
        const b=room===1 ? end : along(q,end,room)
        if (room!==1) floor.push(a,b)
        if (crease==="pleat") {
            const left=along(a,p,.68), right=along(b,q,.68)
            panels.push({ink,points:[a,left,right,b],tip:{index:1,points:[p,q],bend:-1.35}})
        } else if (crease==="left") {
            panels.push({ink,points:[a,q,b],tip:{index:0,points:[p],bend:-.54}})
        } else if (crease==="right") {
            panels.push({ink,points:[a,p,b],tip:{index:1,points:[q],bend:-.54}})
        } else panels.push({ink,points:[a,p,b]})
    }
    return [{ink:"floor",points:floor}].concat(panels)
}

// Turn a point around a chord in the plane of the flat sheet.
function hinge(first,last) {
    const dx=last[0]-first[0], dz=last[1]-first[1], length=Math.hypot(dx,dz)
    const x=-dz/length,z=dx/length
    return {x,z,rotate(p,angle,origin=first) {
        const d=(p[0]-origin[0])*x+(p[1]-origin[1])*z
        const travel=d*(1-Math.cos(angle))+p[2]*Math.sin(angle)
        return [p[0]-x*travel,p[1]-z*travel,d*Math.sin(angle)+p[2]*Math.cos(angle)]
    }}
}

function ease(t) {
    const x=Math.min(1,Math.max(0,t))
    return x*x*(3-2*x)
}

// Linked rooms have fixed material coordinates. As the room grows, the
// sides release the crimp. At grazing angles the far stock rises and
// foreground stock lays down, keeping the marks readable across the floor.
function linkedAngles(room, cameraLift, depth) {
    const rear=cameraLift*ease((depth+.14)/.75)
    const near=cameraLift*ease(-depth/.85)
    const root=1.30-1.14*room+rear*(-1.02+1.77*room)-.79*near*(1-room)
    const outer=1.14-1.08*room+rear*(-.78+1.58*room)-.79*near*(1-room)
    return [root,outer-root]
}

function unfold(folds,span,yaw,opening,dimensions,room,image) {
    const ca=Math.cos(yaw), sa=Math.sin(yaw)
    // Resize the flat pattern first so each flap still turns on its chord.
    const orient=([u,v])=>{
        const x=u*span*dimensions[u<0 ? 0 : 1], y=v*dimensions[v>0 ? 2 : 3]
        return [x*ca+y*sa,y*ca-x*sa,0]
    }
    const paper=[]
    for (const panel of folds) {
        const ink=panel.ink, points=panel.points.map(orient)
        if (ink==="floor") {
            paper.push({ink,points})
            continue
        }
        const main=hinge(points[0],points[points.length-1])
        let [angle,reverse]=room===undefined ? [opening*ease((main.z+.14)/.75),0] :
            linkedAngles(room,opening,main.z)
        if (image) {
            // Vertical side folds are the wings. Each hinge moves its own
            // stock, while the first and last points stay on the floor.
            const side=Math.abs(hinge(panel.points[0],panel.points[panel.points.length-1]).x)
            const [placement,breadth,width]=image
            const open=1-placement
            const tucked=-1.75*(1-Math.pow(side,1.6))+.11*side+.26*(.5-room)
            angle=placement*angle+open*tucked-.58*side*(width-1)
            reverse=reverse*(.35+.65*placement)-open*.58*(1-side)+.86*breadth*(.40+.60*side)
        }
        const exposure=.91*main.x-.38*main.z
        const lifted=points.map((p,i)=>i===0 || i===points.length-1 ? p : main.rotate(p,angle))
        paper.push({ink,points:lifted,exposure,upright:Math.abs(Math.sin(angle)),faceLight:exposure,
                    edge:lifted.slice(1,-1)})
        if (panel.tip) {
            const tip=panel.tip
            const i=tip.index
            const lip=hinge(points[i],points[i+1])
            // Fold the tip back locally, then carry it with the flap.
            // Rotate the face normal in the same order for the light.
            const bend=room===undefined ? (tip.bend ?? 0)*angle : reverse
            const outer=tip.points.map(p=>main.rotate(lip.rotate(orient(p),bend),angle))
            const normal=main.rotate(lip.rotate([0,0,1],bend,[0,0]),angle,[0,0])
            const upright=Math.hypot(normal[0],normal[1])
            const faceLight=upright ? (-.91*normal[0]+.38*normal[1])/upright : 0
            paper.push({ink:"soft",points:[lifted[i],...outer,lifted[i+1]],exposure,upright,faceLight,
                        edge:outer, crease:[lifted[i],lifted[i+1]]})
        }
    }
    return paper
}

// Zero inside the outline, otherwise the distance to its nearest edge.
function distance(points, x, y) {
    let inside = false, best = Infinity
    for (let i = 0, j = points.length-1; i < points.length; j = i++) {
        const a = points[i], b = points[j]
        if ((a[1] > y) !== (b[1] > y) && x < a[0]+(b[0]-a[0])*(y-a[1])/(b[1]-a[1]))
            inside = !inside
        const ex = b[0]-a[0], ey = b[1]-a[1], length = ex*ex+ey*ey
        const t = length ? Math.max(0, Math.min(1, ((x-a[0])*ex+(y-a[1])*ey)/length)) : 0
        best = Math.min(best, Math.hypot(x-a[0]-t*ex, y-a[1]-t*ey))
    }
    return inside ? 0 : best
}

// Intersect a projected ray with the outermost flat paper. A linked
// return skips open edges, where there is no upright stock to meet.
function rim(planes,cx,cy,dx,dy,openings) {
    let reach=0
    for (const plane of planes) {
        const points=plane.points
        for (let i=0,j=points.length-1;i<points.length;j=i++) {
            if (openings && openings.includes(j)) continue
            const a=points[j], b=points[i]
            const ex=b[0]-a[0], ey=b[1]-a[1]
            const det=dx*ey-dy*ex
            if (Math.abs(det)<1e-8) continue
            const t=((a[0]-cx)*dy-(a[1]-cy)*dx)/det
            if (t>=-1e-6 && t<=1.000001)
                reach=Math.max(reach,((a[0]-cx)*ey-(a[1]-cy)*ex)/det)
        }
    }
    return reach ? [cx+reach*dx,cy+reach*dy] : null
}
