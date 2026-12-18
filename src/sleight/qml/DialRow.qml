import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Travel.js" as Travel

RowLayout {
    id: row
    objectName: label + "Row"
    required property string label
    property string choice: ""
    property string choiceHint: ""
    property alias nameButton: choiceButton
    property string nameAction: "about " + label + (choice ? ", " + choice : "")
    property real dragSpan: 0
    property string definition: ""
    signal explain(Item trigger)
    required property real amount
    required property real high
    property real low: 0
    property real step: 1
    property string unit: ""
    property bool logarithmic: false
    property bool localThumb: false
    property int entryPrecision: decimals
    // The word shown for zero when zero means a state rather than a number.
    property string zero: logarithmic ? "off" : ""
    property bool distanceScale: false
    property bool linked: false
    property bool motion: false
    property int sequence: 0
    // Light travels through the existing controls. The reading, hit box
    // and thumb position never depend on this transition.
    // Keep pointer/keyboard intent separate from light received from the map.
    property string region: ""
    HoverHandler { id: rowHover }
    readonly property bool dragging: visible && drag.active
    readonly property bool hovered: visible && (rowHover.hovered || slider.hovered || hover.hovered)
    readonly property bool editing: dragging || (visible && (slider.visualFocus || entry.activeFocus ||
                                                            (choiceButton.visible && choiceButton.visualFocus)))
    readonly property bool pointing: editing || hovered
    readonly property bool lit: linked || pointing
    property real disclosure: 0
    property real contact: lit ? 1 : 0
    readonly property real emphasis: Math.max(contact, disclosure)
    Amplification on contact {
        enabled: row.motion && row.visible
        sequence: row.sequence
    }
    // When the ink itself carries a value, preserve it through amplification.
    property bool tintLabel: false
    readonly property color bright: Theme.mix(hue, "white", tintLabel ? .28 : .76)
    readonly property color reading: Theme.mix(hue, bright, emphasis * (tintLabel ? 1 : .88))
    readonly property int decimals: step < .1 ? 2 : step < 1 ? 1 : 0
    property bool compact: false
    property bool dense: false
    property bool numericOnly: false
    property color hue: Theme.selected
    property color labelInk: Theme.text
    signal edited(real number)
    spacing: row.compact || row.numericOnly ? 2 : 4
    function update(n) {
        n = Math.max(low, Math.min(high, Math.round(n / step) * step))
        if (logarithmic && n < 20) n = n > amount ? 20 : 0
        if (n !== amount) edited(n)
    }
    function fraction(n) {
        return distanceScale ? Math.log(n)/Math.log(high) : logarithmic ? Travel.cutoffPosition(n,high) : (n-low)/(high-low)
    }
    function moveTo(f) {
        update(distanceScale ? Math.pow(high,f) : logarithmic ? Travel.cutoffAt(f,high) : low + f*(high-low))
    }
    // The grid uses each column's preferred width to share surplus space.
    // Size it once for the heaviest label, including the numeric-only rows.
    TextMetrics {
        id: labelSize
        text: row.label
        font.family: Theme.sans.name
        font.pixelSize: 15
        font.weight: Font.ExtraBold
        font.letterSpacing: .138
    }
    // The shared searchlight is the only painted thumb. Keep the real
    // slider under the label so the entire lane still accepts a drag.
    readonly property real thumbPressure: dragging ? 1 : .5
    readonly property real thumbX: lane.x + handle.x + handle.width/2
    readonly property real thumbY: lane.y + slider.y + handle.y + handle.height/2
    Item {
        id: lane
        Layout.fillWidth: !row.numericOnly
        Layout.preferredWidth: Math.max(row.numericOnly ? 0 : 80, Math.ceil(labelSize.advanceWidth))
        implicitHeight: caption.height + (row.numericOnly ? 0 : row.dense ? 14 : row.compact ? 17 : 24)
        Text {
            id: caption
            visible: row.numericOnly
            width: parent.width
            height: row.dense ? 16 : Math.ceil(labelSize.height)
            font.family: Theme.sans.name
            text: row.label
            color: slider.visualFocus ? Theme.light : Theme.mix(row.labelInk, row.bright, row.emphasis)
            font.pixelSize: row.dense ? 14 : 15
            font.weight: slider.visualFocus ? Font.ExtraBold : Math.round(400 + 310 * row.emphasis)
            font.letterSpacing: .138 * row.emphasis
            textFormat: Text.PlainText
        }
        Ink {
            id: choiceButton
            objectName: row.choice ? "chooseSurface" : row.label + "Name"
            visible: !row.numericOnly
            motion: false
            chosen: slider.visualFocus
            width: parent.width
            height: caption.height
            padding: 0
            horizontalPadding: 0
            size: row.dense || row.choice ? 14 : 15
            text: row.choice || row.label
            ink: row.tintLabel ? row.hue : slider.visualFocus ? Theme.light : row.choice ? Theme.selected : row.labelInk
            highlightInk: row.tintLabel ? row.bright : Theme.light
            // Follow the row's existing amplification, including its sequence.
            emphasis: row.emphasis
            Accessible.name: row.nameAction
            Accessible.description: row.choiceHint || row.definition
            onClicked: row.explain(this)
            Keys.onReturnPressed: click()
            Keys.onEnterPressed: click()
            Component.onCompleted: contentItem.horizontalAlignment = Text.AlignLeft
        }
        Slider {
            id: slider
            objectName: row.label + "Slider"
            visible: !row.numericOnly
            anchors.fill: parent
            anchors.topMargin: caption.height
            padding: 0
            hoverEnabled: true
            Accessible.name: row.label
            readonly property bool curved: row.logarithmic || row.distanceScale
            Accessible.description: row.definition
            from: curved ? 0 : row.low
            to: curved ? 1 : row.high
            value: curved ? row.fraction(row.amount) : row.amount
            stepSize: curved ? 0 : row.step
            Keys.onEscapePressed: event => {
                event.accepted = drag.armed
                drag.cancel()
            }
            onActiveFocusChanged: if (!activeFocus) drag.cancel()
            onMoved: row.moveTo(position)
            Keys.onLeftPressed: row.update(row.amount-row.step)
            Keys.onRightPressed: row.update(row.amount+row.step)
            Keys.onUpPressed: row.update(row.amount+row.step)
            Keys.onDownPressed: row.update(row.amount-row.step)
            background: null
            handle: Item {
                id: handle
                Rectangle {
                    anchors.fill: parent
                    color: row.lit ? row.reading : "transparent"
                    border.color: row.reading
                    visible: row.localThumb
                    antialiasing: true
                    property real pressure: row.lit ? row.thumbPressure : 0
                    Amplification on pressure { enabled: visible && row.motion }
                    scale: 1 + .32 * pressure
                }
                width: 6; height: width
                x: (slider.width-width)*row.fraction(row.amount)
                y: (slider.height-height)/2
            }
        }
        // Keep a name press harmless until it becomes a drag.
        // The slider retains keyboard and accessibility actions.
        MouseArea {
            id: drag
            anchors.fill: parent
            enabled: !row.numericOnly
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            preventStealing: true
            property bool armed: false
            property bool active: false
            property bool namePress: false
            property bool fine: false
            property bool vertical: false
            property bool wandered: false
            property point start
            property var stroke
            function cancel() {
                if (active) soundmap.cancelGesture()
                active = armed = false
            }
            onPressed: event => {
                if (event.buttons !== event.button) { cancel(); return }
                slider.forceActiveFocus(Qt.MouseFocusReason)
                armed = true
                start = Qt.point(event.x,event.y)
                fine = event.button === Qt.RightButton
                namePress = event.y < caption.height
                wandered = false
                const span = (namePress || fine) && row.dragSpan ? row.dragSpan : width-6
                stroke = Travel.stroke(row.fraction(row.amount), span, fine)
            }
            function follow(event) {
                if (!armed) return
                const dx = event.x-start.x, dy = start.y-event.y
                wandered = wandered || Math.max(Math.abs(dx), Math.abs(dy)) >= 4
                if (!active) {
                    // Only a drag on the name may choose an axis. Wait for
                    // deliberate motion before choosing between right and up.
                    const canTurn = namePress && row.dragSpan > 0
                    const horizontal=Math.abs(dx), lift=Math.abs(dy)
                    if (namePress) {
                        if (canTurn ? !wandered || (Math.abs(horizontal-lift)<2 && Math.max(horizontal,lift)<8) :
                                      horizontal<4) return
                    } else if (!dx) return
                    vertical = canTurn && Math.abs(dy)>Math.abs(dx)
                    active = true
                    soundmap.gesture(true)
                }
                row.moveTo(stroke(vertical ? dy : dx))
            }
            onPositionChanged: event => follow(event)
            onReleased: event => {
                if (!armed) return
                follow(event)
                armed = false
                if (active) {
                    active = false
                    soundmap.gesture(false)
                } else if (!fine && !wandered && contains(Qt.point(event.x,event.y))) {
                    if (namePress && event.y < caption.height) {
                        row.explain(choiceButton)
                    } else if (!namePress && event.y >= caption.height &&
                               Math.abs(event.x-handle.x-handle.width/2)>handle.width/2) {
                        row.moveTo(Math.max(0, Math.min(1, (event.x-3)/(width-6))))
                    }
                }
            }
            onCanceled: cancel()
            onEnabledChanged: if (!enabled) cancel()
        }
    }
    TextInput {
        id: entry
        objectName: row.label + "Entry"
        Layout.leftMargin: row.numericOnly ? 6 : 0
        Layout.preferredWidth: row.numericOnly ? (row.zero ? 30 : 48) : row.entryPrecision===3 ? 54 : row.compact ? 40 : 49
        Layout.preferredHeight: row.dense ? 30 : 32
        verticalAlignment: row.numericOnly ? TextInput.AlignVCenter : TextInput.AlignTop
        Layout.alignment: row.numericOnly ? Qt.AlignVCenter : Qt.AlignTop
        Accessible.name: row.label + " " + row.unit
        color: activeFocus && !valid ? "#ff907f" :
               activeFocus || (hover.hovered && !row.tintLabel) ? Theme.accent : row.reading
        font.family: Theme.mono.name
        font.pixelSize: text.length>5 ? 12 : text.length===5 && row.compact ? 13 : 15
        horizontalAlignment: row.numericOnly ? TextInput.AlignLeft : TextInput.AlignRight
        activeFocusOnTab: true
        selectByMouse: true
        validator: DoubleValidator { bottom: row.low; top: row.high; decimals: row.entryPrecision; locale: "C"; notation: DoubleValidator.StandardNotation }
        function numberText() {
            return row.entryPrecision>row.decimals ? String(Number(row.amount.toFixed(row.entryPrecision))) :
                                                     row.amount.toFixed(row.decimals)
        }
        function restore() {
            text = row.zero && !row.amount && !activeFocus ? row.zero : numberText()
        }
        Component.onCompleted: restore()
        Connections { target: row; function onAmountChanged() { entry.restore() } }
        onActiveFocusChanged: {
            if (activeFocus) { restore(); selectAll() }
            else { if (text !== "" && valid && text !== numberText()) applyEntry(); restore() }
        }
        readonly property bool valid: acceptableInput && (!row.logarithmic || Number(text)===0 || Number(text)>=20)
        Keys.onReturnPressed: commit()
        Keys.onEnterPressed: commit()
        function applyEntry() {
            if (row.entryPrecision>row.decimals) row.edited(Number(text))
            else row.update(Number(text))
        }
        function commit() {
            if (valid && text!==numberText()) { applyEntry(); restore() }
            selectAll()
        }
        font.bold: activeFocus || row.emphasis > .55
        ToolTip.visible: activeFocus && !valid
        ToolTip.text: row.logarithmic && row.label==="bass focus" ?
                          "Things left as they were\nBass focus\nEnter 0 for off or 20–"+row.high+" Hz.\nsleight-bass-focus-range" :
                          row.logarithmic ? "Things left as they were\nI kept the low bypass setting.\nEnter 0 for off or 20–"+row.high+" Hz.\nsleight-cutoff-range" : row.zero ? "0 for " + row.zero + " or 1–" + row.high + " " + row.unit : row.low+"–"+row.high+" "+row.unit
        Keys.onEscapePressed: { restore(); focus = false }
        Keys.onUpPressed: row.update(row.amount+row.step)
        Keys.onDownPressed: row.update(row.amount-row.step)
        HoverHandler { id: hover }
    }
    Text {
        Layout.preferredWidth: row.numericOnly ? 9 : 19
        Layout.alignment: row.numericOnly ? Qt.AlignVCenter : Qt.AlignTop
        Layout.topMargin: row.numericOnly ? 0 : 1
        // Keep seconds next to the digits without moving the next control
        // when start grows from one digit to five or loop changes to all.
        transform: Translate {
            x: row.numericOnly ? Math.min(0, Math.ceil(entry.contentWidth)-entry.width) : 0
        }
        font.family: Theme.sans.name
        text: row.zero && !row.amount ? "" : row.unit
        color: row.tintLabel ? row.reading : Theme.mix(Theme.quiet, row.bright, row.emphasis)
        font.pixelSize: 13
    }
    // One detent is 120 units. A touchpad or a finer wheel sends fractions,
    // which add up to the same travel.
    property real notch: step
    property real wheelRemainder: 0
    onPointingChanged: if (!pointing) wheelRemainder=0
    WheelHandler {
        onWheel: event => {
            row.wheelRemainder+=event.angleDelta.y
            const steps=Math.trunc(row.wheelRemainder/120)
            row.wheelRemainder-=steps*120
            if (!steps || drag.armed) return
            // Equal ratios for a frequency: a sixth of an octave each detent.
            if (row.logarithmic) row.update(row.amount ? row.amount*Math.pow(2,steps/6) : steps>0 ? 20 : 0)
            else row.update(row.amount+steps*row.notch)
        }
    }
}
