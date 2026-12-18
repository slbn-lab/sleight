import QtQuick

Rectangle {
    required property QtObject theme
    property bool highlighted: false
    property bool selected: false
    color: highlighted ? theme.menuHighlight : "transparent"
    Rectangle {
        visible: parent.selected
        width: 4; height: 4; radius: 2
        x: 9; anchors.verticalCenter: parent.verticalCenter
        color: theme.ink
    }
}
