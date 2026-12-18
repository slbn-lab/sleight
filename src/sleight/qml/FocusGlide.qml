import QtQuick

// Start moving on the first frame, build speed, then coast to the target.
// Use the current position as the start even when interrupted.
PropertyAnimation {
    duration: 170
    easing.type: Easing.BezierSpline
    easing.bezierCurve: [0.26, 0.16, 0.33, 1, 1, 1]
}
