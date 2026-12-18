import QtQuick
import QtQuick.Layouts

Item {
    id: ribbon
    required property QtObject theme
    // Which of the pen's variations this panel takes: its place among its siblings, as the web kit's
    // nth-child rules do, so panels down a window do not share a frame.
    property int inkMark: 0
    Component.onCompleted: {
        if (!parent) return
        for (let i = 0; i < parent.children.length; ++i)
            if (parent.children[i] === ribbon) { inkMark = i % 3; break }
    }
    default property alias contentData: contents.data
    implicitHeight: contents.implicitHeight + theme.ribbonInset * 2
    FacetFrame {
        anchors.fill: parent
        fillColor: theme.well
        lineColor: theme.appearanceActive && theme.appearanceName === "impact" && !theme.inkOn ? theme.rule : "transparent"
        cut: theme.appearanceActive ? 0 : 9
    }
    Rectangle {
        visible: theme.appearanceActive && theme.appearanceName === "nightfall"
        height: 3; width: parent.width
        anchors.top: parent.top; color: theme.ink
    }
    InkPen {
        anchors.fill: parent
        visible: theme.inkOn && theme.appearanceActive
        lineColor: theme.ink
        mark: ribbon.inkMark
    }
    ColumnLayout {
        id: contents
        anchors.fill: parent
        anchors.margins: theme.ribbonInset
        spacing: theme.ribbonSpacing
    }
}
