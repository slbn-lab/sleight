import QtQuick

Rectangle {
    required property QtObject theme
    color: theme.raised
    Rectangle {
        z: -1; x: 0; y: 3
        width: parent.width; height: parent.height
        color: "#50000000"
    }
}
