import QtQuick
import QtQuick.Controls

ApplicationWindow {
    title: "sleight"
    width: Math.max(minimumWidth, Math.min(1240, Screen.desktopAvailableWidth - 48))
    height: Math.max(minimumHeight, Math.min(820, Screen.desktopAvailableHeight - 72))
    minimumWidth: surface.minimumSurfaceWidth
    minimumHeight: surface.minimumSurfaceHeight
    visible: true
    property alias reduced: surface.reduced
    readonly property bool motion: surface.motion
    readonly property real presetDepth: surface.presetDepth
    Surface { id: surface; anchors.fill: parent }
}
