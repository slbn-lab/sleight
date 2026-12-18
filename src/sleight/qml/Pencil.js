.pragma library

function trace(c, points) {
    c.moveTo(points[0][0], points[0][1])
    for (let i=1; i<points.length; ++i) c.lineTo(points[i][0], points[i][1])
    c.closePath()
}

// A folded face can project back-facing. Keep a common winding when
// tracing a union so overlapping stock does not punch holes in the clip.
function traceUnion(c, points) {
    let area=0
    for (let i=0,j=points.length-1;i<points.length;j=i++)
        area+=points[j][0]*points[i][1]-points[j][1]*points[i][0]
    trace(c,area<0 ? points.slice().reverse() : points)
}

function random(i) {
    const q = Math.sin(i*197.7+73)*9271
    return q-Math.floor(q)
}

// Every seam uses the same fixed noise samples. Keep a bounded table for
// the common lengths and evaluate longer seams with the same formula.
const samples=Array.from({length:2048},(_,i)=>random(i))
function grain(v) {
    const i=Math.floor(v), k=v-i
    const a=i>=0 && i<samples.length ? samples[i] : random(i)
    const b=i>=0 && i+1<samples.length ? samples[i+1] : random(i+1)
    return a+(b-a)*k*k*(3-2*k)-.5
}

// Measure the second stroke along the seam, independent of how many
// points the projection used to trace a curve. No noise changes on repaint.
function retrace(c, points, scale) {
    c.beginPath()
    let distance=0
    for (let i=0; i<points.length; ++i) {
        const [x,y]=points[i], [u,v]=points[(i+1)%points.length]
        const length=Math.hypot(u-x,v-y)
        if (length<.001) continue
        const nx=(y-v)/length, ny=(u-x)/length
        const count=Math.ceil(length/(2*scale))
        for (let k=0; k<=count; ++k) {
            const t=k/count, d=(distance+length*t)/scale
            const drift=scale*(2.3*Math.sin(d*.032)+1.15*grain(d*.061)+.64*grain(d*.36))
            const X=x+(u-x)*t+nx*drift, Y=y+(v-y)*t+ny*drift
            if (distance===0 && k===0) c.moveTo(X,Y)
            else c.lineTo(X,Y)
        }
        distance+=length
    }
    c.stroke()
}

// A stable patch of stock at each acoustic contact. The same short marks
// become flecks, fine tooth, parallel threads or loose fibres as the paper
// changes. Keep the centre and the cut edges free of extra contour lines.
function stock(c,x,y,r,angle,seed,amount,light,ink,detail=1) {
    const n=amount*4
    const weight=i=>Math.max(0,1-Math.abs(n-i))
    const glass=weight(0), brick=weight(1), chalk=weight(2)
    const curtain=weight(3), drape=weight(4)
    c.save()
    c.translate(x,y)
    c.rotate(angle)
    c.scale(r,r*.74)
    const wash=c.createRadialGradient(0,0,0,0,0,1)
    wash.addColorStop(0,ink)
    wash.addColorStop(1,"#00000000")
    c.fillStyle=wash
    c.globalAlpha=detail*(.09*brick+.04*chalk+.12*curtain+.25*drape)
    c.fillRect(-1,-1,2,2)
    if (glass) {
        c.save()
        c.rotate(-.34)
        c.scale(1,.23)
        const sheen=c.createRadialGradient(0,0,0,0,0,1)
        sheen.addColorStop(0,light)
        sheen.addColorStop(1,"#00000000")
        c.globalAlpha=detail*.30*glass
        c.fillStyle=sheen
        c.fillRect(-1,-1,2,2)
        c.restore()
    }
    if (n>0) {
        const length=.014*brick+.009*chalk+.065*curtain+.067*drape
        c.lineCap="round"
        c.lineWidth=(1.4*brick+.85*chalk+.95*curtain+1.04*drape)/r
        for (let pass=0;pass<2;pass++) {
            const grain=c.createRadialGradient(0,0,0,0,0,1)
            grain.addColorStop(0,pass ? light : ink)
            grain.addColorStop(1,"#00000000")
            c.strokeStyle=grain
            c.globalAlpha=detail*(pass ? .6 : .85)*(.57*brick+.38*chalk+.45*curtain+.42*drape)
            c.beginPath()
            for (let i=0;i<178;i++) {
                const k=(seed*400+pass*180+i)*4
                const u=random(k)*2-1, v=random(k+1)*2-1
                if (u*u+v*v>1) continue
                const a=(random(k+2)-.5)*(5*(brick+chalk)+.12*curtain+1.7*drape)
                const reach=length*(.4+random(k+3))
                c.moveTo(u,v)
                c.lineTo(u+reach*Math.cos(a),v+reach*Math.sin(a))
            }
            c.stroke()
        }
    }
    c.restore()
}

// Draw each finish in the flap's own frame. The first and last points
// are the hinge, including on the small return folds.
function texture(c,points,amount,theme,unit,detail=1) {
    const [x,y]=points[0], [u,v]=points[points.length-1]
    const length=Math.hypot(u-x,v-y)
    if (length<.5) return
    const cos=(u-x)/length, sin=(v-y)/length
    let depth=0, left=0, right=length
    for (const [a,b] of points) {
        const along=(a-x)*cos+(b-y)*sin, across=(b-y)*cos-(a-x)*sin
        left=Math.min(left,along)
        right=Math.max(right,along)
        if (Math.abs(across)>Math.abs(depth)) depth=across
    }
    if (Math.abs(depth)<.5) return
    c.save()
    c.beginPath()
    trace(c,points)
    c.clip()
    c.translate(x,y)
    c.rotate(Math.atan2(v-y,u-x))
    if (depth<0) c.scale(1,-1)
    depth=Math.abs(depth)
    const pos=amount*4, lo=Math.floor(pos), hi=Math.ceil(pos)
    const {page,text,quiet,selected,stock,fold,accent}=theme
    const mix=colors=>theme.mix(colors[lo],colors[hi],pos-lo)
    const tint=mix([selected,accent,quiet,fold,stock])
    c.fillStyle=tint
    c.globalAlpha=detail*(.15+.21*amount)
    c.fillRect(left,0,right-left,depth)
    if (theme.texture==="dye") {
        const wash=c.createLinearGradient(0,depth*1.2,0,-depth*.4)
        wash.addColorStop(0,mix([text,accent,quiet,selected,stock]))
        wash.addColorStop(.55,mix([selected,fold,text,accent,fold]))
        wash.addColorStop(1,mix([fold,stock,quiet,fold,page]))
        c.fillStyle=wash
        c.globalAlpha=detail*.76
        c.fillRect(left,0,right-left,depth)
        c.globalAlpha=detail*.15
        for (let i=0;i<32;i++) {
            c.fillStyle=i%2 ? text : page
            c.fillRect(left+random(2*i)*(right-left),random(2*i+1)*depth,unit*52,unit)
        }
    } else {
        const scale=Math.min(unit,depth/22)
        c.globalAlpha=detail*.8
        c.fillRect(left,0,right-left,18*scale)
        // Crossfade fixed stitches so a softness edit never slides the seam.
        for (let i=lo;i<=hi;i++) {
            const step=[100,36,10,14,22][i]*unit
            const run=[101,29,4,8,17][i]*unit
            const end=[6,6,6,16,24][i]*scale
            c.globalAlpha=detail*.92*(1-Math.abs(i-pos))
            c.lineWidth=4*scale
            c.strokeStyle=i%2 ? page : text
            c.beginPath()
            for (let a=Math.floor(left/step)*step;a<right;a+=step) {
                c.moveTo(a,6*scale)
                c.lineTo(a+run,end)
            }
            c.stroke()
            if (i===4) {
                c.strokeStyle=page
                c.lineWidth=3*scale
                c.beginPath()
                for (let a=Math.floor(left/step)*step;a<right;a+=step) {
                    c.moveTo(a,end)
                    c.lineTo(a+run,6*scale)
                }
                c.stroke()
            }
        }
    }
    c.restore()
}

// Match faceAt: keep only the part of a flap nearest this contact.
function region(points,contacts,index) {
    const [x,y]=contacts[index]
    for (const [u,v] of contacts) {
        if (!points.length) break
        const side=([a,b])=>(a-(x+u)/2)*(u-x)+(b-(y+v)/2)*(v-y)
        const kept=[]
        let prior=points[points.length-1], prev=side(prior)
        for (const point of points) {
            const next=side(point)
            if ((prev>0)!==(next>0)) {
                const t=prev/(prev-next)
                kept.push([prior[0]+t*(point[0]-prior[0]),prior[1]+t*(point[1]-prior[1])])
            }
            if (next<=0) kept.push(point)
            prior=point
            prev=next
        }
        points=kept
    }
    return points
}
