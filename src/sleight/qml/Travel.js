.pragma library

// One stroke spans a normalized parameter. Use the desktop's cursor motion,
// including its acceleration. Keep the unrounded origin between events.
function stroke(start, span, fine) {
    const distance = span * (fine ? 4 : 1)
    let base = start
    return delta => {
        const offset = delta / distance
        const next = Math.min(1, Math.max(0, base + offset))
        // Discard excess travel at either stop so reversal works immediately.
        if (base + offset !== next) base = next - offset
        return next
    }
}

// Reserve the first interval for off, then use equal travel per octave.
function cutoffPosition(hz, high) {
    return hz ? (1 + 50*Math.log10(hz/20)) / (1 + 50*Math.log10(high/20)) : 0
}

function cutoffAt(position, high) {
    const n = position * (1 + 50*Math.log10(high/20))
    return n < 0.5 ? 0 : Math.round(20*Math.pow(10, Math.max(0, n-1)/50))
}
