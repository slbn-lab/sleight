import QtQuick

// The same rise and release for a single control or a sequence of linked rows.
Behavior {
    property int sequence: 0
    SequentialAnimation {
        id: response
        PauseAnimation { duration: 18 + sequence * 17 }
        NumberAnimation { duration: 150; easing.type: Easing.InOutQuad }
    }
    onEnabledChanged: if (!enabled) response.complete()
}
