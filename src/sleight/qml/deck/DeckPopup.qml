import QtQuick
import QtQuick.Controls

Popup {
    id: popup
    required property QtObject theme
    required property Item anchorItem
    property bool alignRight: false
    property real requestedWidth: anchorItem.width
    property real preferredContentHeight: 0
    parent: Overlay.overlay
    padding: theme.menuPadding
    width: Math.max(1, Math.min(requestedWidth, parent ? parent.width - 2 * padding : requestedWidth))
    background: DeckPopupPanel { theme: popup.theme }
    // Explicitly position after Qt's opening adjustment, and on resize/content
    // changes. One calculation handles above/below placement and window edges.
    function reposition() {
        if (!parent || !anchorItem) return
        const point = anchorItem.mapToItem(parent, 0, 0)
        const gap = theme.popupGap
        const desired = Math.min(theme.popupMaxHeight, preferredContentHeight + 2 * padding)
        const below = Math.max(0, parent.height - point.y - anchorItem.height - gap - padding)
        const above = Math.max(0, point.y - gap - padding)
        const useAbove = below < desired && above > below
        height = Math.max(1, Math.min(desired, useAbove ? above : below))
        x = Math.max(padding, Math.min(parent.width - width - padding,
            point.x + (alignRight ? anchorItem.width - width : 0)))
        y = useAbove ? Math.max(padding, point.y - gap - height) : point.y + anchorItem.height + gap
    }
    onAboutToShow: reposition()
    onOpened: reposition()
    onWidthChanged: if (visible) reposition()
    onPreferredContentHeightChanged: if (visible) reposition()
    Connections {
        target: popup.parent
        function onWidthChanged() { if (popup.visible) popup.reposition() }
        function onHeightChanged() { if (popup.visible) popup.reposition() }
    }
    Connections {
        target: popup.anchorItem
        function onXChanged() { if (popup.visible) popup.reposition() }
        function onYChanged() { if (popup.visible) popup.reposition() }
        function onWidthChanged() { if (popup.visible) popup.reposition() }
        function onHeightChanged() { if (popup.visible) popup.reposition() }
    }
}
