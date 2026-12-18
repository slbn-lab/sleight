import QtQuick

Item {
    id: panel
    required property bool motion
    signal picked(string name)
    function openList(current) {
        // Don't reenumerate hardware on every transport notification.
        sources.model=soundmap.inputs.slice(1)
        sources.currentIndex=sources.count ? Math.max(0,sources.model.indexOf(current)) : -1
        sources.forceActiveFocus()
        sources.positionViewAtIndex(sources.currentIndex,ListView.Contain)
    }
    ListView {
        id: sources
        objectName: "deviceList"
        anchors.fill: parent
        anchors.leftMargin: 34
        anchors.rightMargin: 24
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        activeFocusOnTab: true
        keyNavigationEnabled: true
        Keys.onReturnPressed: if (currentItem) panel.picked(currentItem.text)
        Keys.onSpacePressed: if (currentItem) panel.picked(currentItem.text)
        delegate: Ink {
            required property int index
            required property string modelData
            width: sources.width
            // Measure long device names at full weight so highlighting cannot
            // reflow the list underneath the pointer.
            implicitHeight: Math.max(36, wrapped.implicitHeight + 10)
            Text {
                id: wrapped
                visible: false
                width: parent.availableWidth
                text: parent.text
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: parent.face
                font.pixelSize: parent.size
                font.weight: 710
                font.letterSpacing: .138
            }
            text: modelData
            focusPolicy: Qt.NoFocus
            Accessible.role: Accessible.ListItem
            Accessible.selected: ListView.isCurrentItem
            ink: aim.inkAt(y+height/2-sources.contentY,height)
            motion: panel.motion && !sources.moving
            highlighted: ListView.isCurrentItem && sources.activeFocus
            Component.onCompleted: {
                contentItem.wrapMode=Text.Wrap
                contentItem.elide=Text.ElideNone
                contentItem.horizontalAlignment=Text.AlignLeft
            }
            onHoveredChanged: if (hovered) sources.currentIndex=index
            onClicked: panel.picked(text)
        }
    }
    Row {
        visible: !sources.count
        Accessible.name: "No capture devices"
        Accessible.role: Accessible.StaticText
        spacing: 5
        Repeater { model: 3; Rectangle { width: 6; height: 6; color: "transparent"; border.color: Theme.quiet } }
    }
    Attention {
        id: aim
        motion: panel.motion && !sources.moving
        visible: sources.currentItem && focusY>=3 && focusY+3<=panel.height
        destination: sources.currentItem ? sources.currentItem.y+sources.currentItem.height/2-sources.contentY : 0
        focusInk: sources.activeFocus ? Theme.accent : Theme.selected
    }
}
