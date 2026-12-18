import QtQuick
import QtQuick.Controls

ComboBox {
    id: control
    required property QtObject theme
    property real menuWidth: width
    property bool arrowOnly: false
    property bool alignPopupRight: false
    property int annotatedIndex: -1
    property string annotation: ""
    property bool lowercaseOptions: false
    property bool commandStyle: false
    property bool wrapOptions: false
    leftPadding: 0
    rightPadding: 0
    implicitHeight: theme.commandHeight
    font.family: theme.fontFamily
    font.weight: Font.Bold
    font.pixelSize: commandStyle ? theme.commandFontSize : theme.menuFontSize
    contentItem: Item {
        implicitWidth: 64
        implicitHeight: 16
        Text {
            anchors.fill: parent
            visible: !control.arrowOnly
            leftPadding: control.commandStyle ? 9 : 8
            rightPadding: control.commandStyle ? 9 : 12
            text: control.displayText
            color: !control.enabled ? theme.disabled : control.commandStyle && control.hovered ? theme.accent : theme.ink
            font: control.font
            elide: Text.ElideRight
            horizontalAlignment: control.commandStyle ? Text.AlignHCenter : Text.AlignLeft
            verticalAlignment: Text.AlignVCenter
        }
    }
    background: Item {
        implicitWidth: 0
        implicitHeight: 0
        Rectangle {
            visible: control.visualFocus
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: 24
            height: 1
            color: theme.ink
        }
    }
    indicator: Item {
        visible: !control.commandStyle || control.arrowOnly
        x: control.arrowOnly ? (control.width - width) / 2 : control.width - width - 7
        y: (control.height - height) / 2
        width: 14
        height: 10
        readonly property color ink: !control.enabled ? theme.disabled : control.hovered ? theme.accent : theme.ink
        Rectangle { x: 0.4; y: 3.6; width: 8; height: 1.8; radius: 0.9; rotation: 35; color: parent.ink }
        Rectangle { x: 5.6; y: 3.6; width: 8; height: 1.8; radius: 0.9; rotation: -35; color: parent.ink }
    }
    delegate: ItemDelegate {
        required property string modelData
        required property int index
        width: control.popup.availableWidth
        height: Math.max(theme.menuRowHeight, contentItem.implicitHeight + 2 * theme.menuVerticalPadding)
        leftPadding: theme.menuSelectionPadding
        rightPadding: theme.menuTextPadding
        topPadding: theme.menuVerticalPadding
        bottomPadding: theme.menuVerticalPadding
        highlighted: control.highlightedIndex === index
        text: modelData
        contentItem: Text {
            text: (index === control.annotatedIndex && control.annotation.length ? control.annotation + " · " : "") + (control.lowercaseOptions ? modelData.toLowerCase() : modelData)
            color: theme.ink
            font.family: control.font.family
            font.weight: control.font.weight
            font.pixelSize: control.arrowOnly ? theme.menuFontSize : control.font.pixelSize
            wrapMode: control.wrapOptions ? Text.Wrap : Text.NoWrap
            elide: control.wrapOptions ? Text.ElideNone : Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
        background: DeckMenuHighlight {
            theme: control.theme
            highlighted: parent.highlighted || parent.hovered
            selected: index === control.currentIndex
        }
    }
    popup: DeckPopup {
        objectName: control.objectName + "Popup"
        theme: control.theme
        anchorItem: control
        alignRight: control.alignPopupRight
        requestedWidth: control.menuWidth
        preferredContentHeight: list.contentHeight
        contentItem: ListView {
            id: list
            clip: true
            model: control.delegateModel
            currentIndex: control.highlightedIndex
            ScrollBar.vertical: ScrollBar {}
        }
    }
}
