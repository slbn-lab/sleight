// Offline design check. Pass the origami-ui skill directory as the argument.
// The application and its build have no dependency on the workbench.
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")
const bench = path.resolve(process.argv[2], "scripts")
const P = require(path.join(bench, "paper.js"))
const {sweep} = require(path.join(bench, "verify.js"))
const file = path.join(__dirname, "../src/sleight/qml/Folds.js")
const source = fs.readFileSync(file, "utf8").replace(/^\.pragma library/, "")
const {forms, outline, unfold, linkedOutline, flatFit} = vm.runInNewContext(source + "\n;({forms, outline, unfold, linkedOutline, flatFit})")

function study(name, yaw, room, span) {
    const edges = forms[name].edges
    const blank = outline(name, .18 + .82 * room)
    const pose = p => unfold(blank, span, yaw * Math.PI / 180, p * (.20 + 1.13 * room), [1,1,1,1,1,1])
    const flat = pose(0)
    return p => {
        const sheet = P.sheet(name)
        pose(p).forEach((face, i) => {
            const points = face.points.map((v, j) =>
                [...flat[i].points[j].slice(0, 2), ...v].map(n => 250 * n))
            // The bench takes convex counterclockwise faces. Separate
            // the stationary border strips from the core for shorter folds.
            if (i === 0 && room < 1) {
                const core = []
                let j = 0
                edges.forEach(([,cut], k) => {
                    const a = points[j++]
                    core.push(a)
                    if (!cut.length) return
                    const u = points[j++], v = points[j++]
                    sheet.add("strip" + k, points[j % points.length], v, u, a)
                })
                sheet.add("core", ...core.reverse())
            } else sheet.add("face" + i, ...points.reverse())
        })
        return {sheets: [sheet.finish()]}
    }
}

// Each size has its own crease pattern. Sweep the hinges of each blank
// separately, including the older independently adjustable spans.
const linked = [2, 10, 30, 50].map(size => [Math.log(size/2)/Math.log(25), .92])
for (const name of Object.keys(forms)) {
    for (const [room, span] of [...linked, [.5, .84], [0, 1]]) {
        for (const yaw of [0, 90, -137]) {
            const report = sweep(study(name, yaw, room, span))
            console.log(JSON.stringify({name, yaw, room, span, ...report}))
            if (report.coincident.length) process.exitCode = 1
        }
    }
}


function linkedStudy(name, yaw, drive) {
    const blank = linkedOutline(name)
    const heading = yaw * Math.PI / 180
    const pose = (lift, size) => unfold(blank, .92, heading, lift, [1,1,1,1,1,1], size)
    // Without a room parameter, zero opening yields the unfolded blank.
    const flat = pose(0)
    return p => {
        const [lift, size] = drive(p)
        const sheet = P.sheet(name)
        pose(lift, size).forEach((face, i) => {
            const points = face.points.map((v, j) =>
                [...flat[i].points[j].slice(0, 2), ...v].map(n => 250 * n))
            sheet.add("face" + i, ...points.reverse())
        })
        return {sheets: [sheet.finish()]}
    }
}

// Use the actual camera and room trajectories, with an interrupted
// reversal in each sweep. The workbench rejects moving material seams.
const reverse = p => p < .66 ? p/.66 : (1-p)/.34
for (const name of Object.keys(forms)) {
    for (const yaw of [0, 90, -137, 38]) {
        for (const [axis, fixed, drive] of [
            ...[0, .4, 1].map(lift => ["room", lift, p => [lift, reverse(p)]]),
            ...[0, .5, 1].map(size => ["camera", size, p => [reverse(p), size]])
        ]) {
            const report = sweep(linkedStudy(name, yaw, drive))
            console.log(JSON.stringify({name, yaw, axis, fixed, ...report}))
            if (report.coincident.length) process.exitCode = 1
        }
    }
}

// The same fit must hold the whole linked sheet at each size. The
// tightest possible field has 2 logical pixels outside the fitted stock.
for (const name of Object.keys(forms)) {
    const blank = linkedOutline(name)
    for (let yaw = -180; yaw < 180; yaw += 3) {
        const heading = yaw * Math.PI / 180
        for (let tilt = 12; tilt <= 90; tilt += 3) {
            const pitch = tilt * Math.PI / 180
            const sin = Math.sin(pitch), cos = Math.cos(pitch)
            const fit = flatFit(name, .92, heading, 1/.96, 1/(.94*sin))
            const lift = 1-Math.pow(1-Math.max(0,(51-tilt)/39),2)
            for (let n = 0; n <= 8; n++) {
                const pose = unfold(blank, .92, heading, lift, [1,1,1,1,1,1], n/8)
                for (const face of pose)
                    for (const [x,y,z] of face.points)
                        if (Math.abs(x*fit)>1/.96 || Math.abs((y*sin+z*cos)*fit)>1/.94)
                            throw Error(JSON.stringify({name, yaw, tilt, size:n/8, x,y,z, fit}))
            }
        }
    }
}
