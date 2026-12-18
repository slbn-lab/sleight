import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtCore
import QtQuick.Shapes
import "Listening.js" as Listening

// Shared by the ordinary Quick window and assembly's widget-based trial.
Rectangle {
    id: window
    objectName: "soundmapSurface"
    readonly property string themeName: Theme.name
    readonly property string shapeName: Theme.shape
    readonly property string textureName: Theme.texture
    readonly property string finishName: Theme.finish
    readonly property color quietInk: Theme.quiet
    focus: true
    property bool hostActive: Window.active
    readonly property Item activeFocusItem: Window.activeFocusItem
    color: Theme.page
    property bool seekInput: false
    property bool reduced: preferences.reduced
    readonly property bool motion: hostActive && visible && !reduced
    readonly property int minimumSurfaceWidth: 540
    readonly property int minimumSurfaceHeight: 480
    readonly property bool tight: width < 660
    readonly property bool narrow: width < 820 || height < (soundmap.liveOn ? 620 : 540)
    // Reserve a stable home for the longest gesture hint, even when idle.
    readonly property bool foldsHint: width >= 920 && (soundmap.liveOn || width < 1120)
    readonly property bool inlineHint: (!soundmap.liveOn && width >= 1120) ||
                                       (foldsHint && controlsButton.progress === 0)
    readonly property real backgroundInk: 1 - .64 * guide.progress
    readonly property real guideFade: Math.max(0, 1-5*guide.progress)
    // Leave the field recognizable alongside the preset choices. Quiet fine
    // detail and the actual area occupied by the words first.
    property real presetDepth: presets.projecting ? 1 : 0
    Behavior on presetDepth {
        enabled: window.motion
        FocusGlide { id: returnInk; duration: 190 }
    }
    onMotionChanged: if (!motion) { chargeTurn.complete(); menuFade.complete(); returnInk.complete(); guideTurn.complete(); sliderTurn.complete() }
    Settings {
        id: preferences
        property bool reduced: false
        // Zero uses the default travel for relative gestures.
        property real dragSpan: 0
    }
    readonly property real minimumStroke: 24
    readonly property real dragSpan: preferences.dragSpan >= minimumStroke && isFinite(preferences.dragSpan) ? preferences.dragSpan : 0
    function ease(t) {
        const v = Math.max(0, Math.min(1, t))
        return v * v * (3 - 2*v)
    }
    component Parameter: DialRow {
        dragSpan: window.dragSpan
        motion: window.motion
        property color subjectInk: region === "source" || region === "depth" ? Theme.placementInk :
                                   region === "focus" ? Theme.listeningInk :
                                   region === "walls" && !logarithmic ? Theme.roomInk : Theme.widthInk
        onExplain: trigger => explanation.show(this, trigger)
    }
    component FieldRow: Parameter {
        contact: lit || searchlight.row === this ? 1 : 0
        onPointingChanged: if (pointing && visible) {
            controlsButton.preview = false
            controls.lastRow = this
        }
        compact: stage.stacked || stage.bankHeight < (!field.spatial ? 710 : field.combined ? 640 : 490)
        dense: !field.spatial ? stage.bankHeight < 670 : field.combined && stage.bankHeight < 550
        // Where another row would crowd the map, use the existing group labels.
        labelInk: controls.headings ? Theme.text : subjectInk
        // Hold the label and reading bright through contact and disclosure.
        readonly property real phase: controls.phaseAt(y, height)
        opacity: window.ease(phase * 2)
        // Carry a little ink through nearby rows in the same column.
        readonly property real passing: {
            if (!searchlight.row || !searchlight.inFlight) return 0
            const dx = searchlight.focusX - (stage.parent.x + stage.x + controls.x + x)
            if (dx < 0 || dx > width) return 0
            const dy = searchlight.focusY - (stage.parent.y + stage.y + controls.y + y + thumbY)
            return .36 * searchlight.inFlight * window.ease(1 - Math.abs(dy) / (1.8 * height))
        }
        disclosure: Math.max(passing, window.ease(1 - Math.abs(2 * phase - 1)))
    }
    component ActionButton: Ink { motion: window.motion }
    component ComparisonButton: Ink {
        required property string purpose
        readonly property string hint: text + (chosen ? " on" : " off") + "  ·  " + purpose
        motion: window.motion
        enabled: soundmap.liveOn || soundmap.canPlay
        Accessible.description: purpose
        Accessible.checkable: true
        Accessible.checked: chosen
    }
    component Heading: Text {
        objectName: "heading-" + text
        font.family: Theme.serif.name
        font.pixelSize: 18
        textFormat: Text.PlainText
        Accessible.role: Accessible.Heading
        Accessible.name: text
        Layout.topMargin: 8
    }
    component Caption: Text {
        font.family: Theme.sans.name
        color: Theme.quiet
        font.pixelSize: 14
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
    property real menuDepth: sources.visible || viewMenu.visible ? 1 : 0
    Behavior on menuDepth {
        enabled: window.motion
        NumberAnimation { id: menuFade; duration: 185; easing.type: Easing.OutCubic }
    }
    component Sheet: Popup {
        x: (window.width-width)/2
        y: (window.height-height)/2
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        modal: true
        focus: true
        width: Math.min(window.width-32,560)
        padding: 14
        background: null
        Overlay.modal: Rectangle { color: Qt.rgba(Theme.page.r,Theme.page.g,Theme.page.b,.96) }
    }

    Sheet {
        id: explanation
        objectName: "parameterSheet"
        property Item subject
        readonly property var references: subject ? Listening.scale(subject.label, field.combined, field.six) : [""]
        property Item opener
        readonly property bool surfaces: subject === distanceRow || (subject === materialRow && !field.six)
        readonly property bool material: subject === materialRow && field.six
        function show(row, trigger) {
            subject = row
            opener = trigger
            open()
        }
        function surfaceButton(index) {
            if (index >= 6) return index === 6 ? linkButton : pairButton
            return field.six ? individual.itemAt(index).nameButton : faceChoices.itemAt(index)
        }
        function chooseFace(index) {
            const current = field.face
            field.face = index
            if (!field.separate) soundmap.chooseWalls(index,current)
            close()
        }
        width: Math.min(window.width-32,420)
        height: options.implicitHeight + 2*padding
        onOpened: {
            const selected = field.separate ? field.face : field.six ? 6 : 7
            const target = surfaces ? surfaceButton(selected) : dismissExplanation
            target.forceActiveFocus(Qt.PopupFocusReason)
        }
        onClosed: if (opener && opener.visible) opener.forceActiveFocus(Qt.PopupFocusReason)
        contentItem: Column {
            id: options
            Heading {
                text: explanation.subject ? explanation.subject.label.toLowerCase() : ""
                color: explanation.subject ? explanation.subject.subjectInk : Theme.text
                height: 30
            }
            Caption {
                objectName: "parameterText"
                text: explanation.subject ? explanation.subject.definition.toLowerCase() : ""
                color: Theme.text
                width: parent.width
                font.pixelSize: 16
                bottomPadding: 10
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Column {
                width: parent.width
                spacing: explanation.surfaces ? 1 : 4
                bottomPadding: 10
                Caption {
                    objectName: "listeningPrompt"
                    text: explanation.references[0]
                    font.family: Theme.serif.name
                    font.pixelSize: 17
                    color: Theme.text
                    bottomPadding: 3
                }
                Repeater {
                    model: explanation.references.slice(1)
                    Row {
                        required property var modelData
                        required property int index
                        objectName: "reference-" + index
                        spacing: 14
                        Accessible.role: Accessible.StaticText
                        Accessible.name: modelData.join(" ")
                        Caption {
                            width: 84
                            horizontalAlignment: Text.AlignRight
                            font.family: Theme.mono.name
                            color: explanation.subject ? explanation.subject.subjectInk : Theme.text
                            text: modelData[0]
                        }
                        Caption {
                            width: options.width - 98
                            font.pixelSize: 15
                            text: modelData[1]
                        }
                    }
                }
            }
            // Keep six independent edits in one place. The selected name
            // chooses the surface shown on the map when the sheet closes.
            Repeater {
                id: individual
                model: explanation.surfaces && field.six ? soundmap.faces : []
                DialRow {
                    required property int index
                    required property string modelData
                    width: options.width
                    dense: window.height < 550
                    label: modelData
                    nameAction: "show " + label + " on the map"
                    nameButton.objectName: "surface-" + index
                    nameButton.chosen: field.separate && field.face === index
                    definition: "Distance from the listener to the " + label + " surface."
                    localThumb: true
                    motion: window.motion
                    dragSpan: window.dragSpan
                    low: distanceRow.low; high: distanceRow.high; step: distanceRow.step
                    unit: distanceRow.unit; notch: distanceRow.notch
                    amount: soundmap.boundaries[index]
                    onEdited: n => {
                        if (!field.separate) field.face = index
                        soundmap.editSurfaceDistance(index,n)
                    }
                    onExplain: explanation.chooseFace(index)
                    Keys.onUpPressed: explanation.surfaceButton((index+7)%8).forceActiveFocus()
                    Keys.onDownPressed: explanation.surfaceButton(index+1).forceActiveFocus()
                }
            }
            Repeater {
                id: faceChoices
                model: explanation.surfaces && !field.six ? soundmap.faces : []
                ActionButton {
                    required property int index
                    required property string modelData
                    text: modelData
                    objectName: "surface-" + index
                    x: -6
                    height: window.height < 550 ? 30 : implicitHeight
                    width: options.width
                    Component.onCompleted: contentItem.horizontalAlignment = Text.AlignLeft
                    Keys.onUpPressed: explanation.surfaceButton((index+7)%8).forceActiveFocus()
                    Keys.onDownPressed: explanation.surfaceButton(index+1).forceActiveFocus()
                    onClicked: explanation.chooseFace(index)
                }
            }
            Row {
                x: -10
                ActionButton {
                    id: linkButton
                    objectName: "surface-6"
                    visible: explanation.surfaces
                    text: field.separate ? "link all to " + field.faceName : "linked"
                    chosen: field.six && !field.separate
                    Keys.onUpPressed: explanation.surfaceButton(5).forceActiveFocus()
                    Keys.onDownPressed: pairButton.forceActiveFocus()
                    onClicked: { soundmap.chooseWalls(-1,field.face); explanation.close() }
                }
                ActionButton {
                    id: pairButton
                    objectName: "surface-7"
                    visible: explanation.surfaces
                    text: "two walls"
                    chosen: !field.six
                    Keys.onUpPressed: linkButton.forceActiveFocus()
                    Keys.onDownPressed: explanation.surfaceButton(0).forceActiveFocus()
                    onClicked: { soundmap.chooseWalls(-2,field.face); explanation.close() }
                }
                ActionButton {
                    objectName: "nextMaterial"
                    visible: explanation.material
                    text: "next material"
                    onClicked: { field.nextMaterial(); explanation.close() }
                }
                ActionButton {
                    id: dismissExplanation
                    objectName: "closeExplanation"
                    text: "close"
                    onClicked: explanation.close()
                }
            }
        }
    }
    component ReadingPage: Flickable {
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Keys.onDownPressed: contentY=Math.min(Math.max(0,contentHeight-height),contentY+44)
        Keys.onUpPressed: contentY=Math.max(0,contentY-44)
    }

    FileDialog {
        id: song
        title: "open a song"
        onAccepted: soundmap.openSong(selectedFile)
    }
    FileDialog {
        id: loadPreset
        title: "open a soundmap preset"
        nameFilters: ["Soundmap presets (*.json)"]
        onAccepted: soundmap.importPreset(selectedFile)
    }
    FileDialog {
        id: savePreset
        title: "save a soundmap preset"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: ["Soundmap presets (*.json)"]
        onAccepted: soundmap.exportPreset(selectedFile)
    }
    FolderDialog {
        id: recordFolder
        objectName: "recordFolder"
        title: "default recording folder"
        function choose() {
            currentFolder = soundmap.recordingFolder
            open()
        }
        onAccepted: soundmap.setRecordingFolder(selectedFolder)
    }
    FileDialog {
        id: saveAudio
        title: "save audio"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "wav"
        nameFilters: ["WAV audio (*.wav)"]
        onAccepted: soundmap.saveAudio(selectedFile)
    }

    Caption {
        id: fieldHint
        // A render can begin on every wheel tick. Keep its text in
        // the same line so the field and transport never move.
        objectName: "fieldHint"
        readonly property string monoHint: "mono  ·  right-click for stereo  ·  saves stay stereo"
        text: soundmap.mono && !soundmap.monoLatched ? "mono  ·  release for stereo" :
              monoButton.hovered || monoButton.visualFocus ?
                  (soundmap.monoLatched ? monoHint : "hold for mono  ·  right-click to keep it") :
              soundmap.liveOn && (recordButton.hovered || recordButton.visualFocus) ? recordButton.Accessible.description :
              soundmap.working ? soundmap.note :
              original.hovered || original.visualFocus ? original.hint :
              field.widthRow==="spread" ? "drag either square by the triangle for "+field.spreadLabel :
              field.widthRow==="stereo" ? "drag either square by the crescent for "+field.wideningLabel :
              field.widthRow==="order" ? (soundmap.stereoWidth ? "0% widens before 3D  ·  100% widens after 3D" :
                                   "raise "+field.wideningLabel+" to hear the blend") :
              distanceRow.pointing && !field.adjusting && !explanation.visible ? distanceRow.choiceHint :
              field.six && materialRow.pointing && !field.adjusting ?
                  field.materialLabel(field.material)+"  ·  "+Math.round(field.material*100)+"% soft  ·  click the name for softness" :
              field.listenerPointed && !field.adjusting ? field.focusHint :
              field.showingHint ? field.hint : soundmap.monoLatched ? monoHint :
              soundmap.liveOn ? "" : soundmap.note
        opacity: presets.visible ? 0 : window.guideFade
        Layout.minimumWidth: 0
        Layout.preferredWidth: 0
        Layout.preferredHeight: 20
        wrapMode: Text.NoWrap
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
        ToolTip.visible: truncated && hintHover.hovered
        ToolTip.text: text
        HoverHandler { id: hintHover }
        font.bold: field.activeFocus
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignHCenter
        font.pixelSize: 13
    }
    RowLayout {
        id: viewControls
        opacity: window.backgroundInk
        ActionButton {
            visible: !soundmap.unifiedView
            Layout.preferredWidth: window.tight && soundmap.binaural ? 42 : 76
            chosen: soundmap.binaural
            text: soundmap.binaural ? "3D" : "stereo"
            Accessible.name: soundmap.binaural ? "3D source" : "stereo pan"
            onClicked: soundmap.useBinaural(!soundmap.binaural)
        }
        ActionButton {
            id: viewButton
            objectName: "view"
            visible: field.spatial
            text: field.viewName
            chosen: viewMenu.visible
            Accessible.name: text + " view"
            Accessible.description: "choose view"
            Layout.preferredWidth: window.tight ? 114 : 125
            onClicked: viewMenu.open()
            Keys.onPressed: event => {
                if (event.key === Qt.Key_V) { field.changeView(); event.accepted = true }
            }
        }
    }
    Sheet {
        id: viewMenu
        objectName: "viewMenu"
        parent: viewButton
        x: 0
        y: viewButton.height
        width: viewButton.width
        height: viewChoices.implicitHeight
        padding: 0
        Overlay.modal: Item {}
        onOpened: viewOptions.itemAt(field.nextView).forceActiveFocus(Qt.PopupFocusReason)
        onClosed: viewButton.forceActiveFocus(Qt.PopupFocusReason)
        contentItem: Column {
            id: viewChoices
            Repeater {
                id: viewOptions
                model: field.views
                ActionButton {
                    required property int index
                    required property var modelData
                    objectName: "view-" + text
                    text: modelData.name
                    visible: index !== field.viewIndex
                    width: viewChoices.width
                    highlighted: activeFocus
                    onHoveredChanged: if (hovered) forceActiveFocus(Qt.MouseFocusReason)
                    function move(step) {
                        const n = viewOptions.count
                        let next = (index + step + n) % n
                        if (next === field.viewIndex) next = (next + step + n) % n
                        viewOptions.itemAt(next).forceActiveFocus(Qt.TabFocusReason)
                    }
                    Keys.onUpPressed: move(-1)
                    Keys.onDownPressed: move(1)
                    Keys.onReturnPressed: click()
                    Keys.onEnterPressed: click()
                    onClicked: {
                        viewMenu.close()
                        field.changeView(index)
                    }
                }
            }
        }
    }
    RowLayout {
        id: liveLegend
        Caption { visible: soundmap.liveOn && field.spatial; text: "input"; color: soundmap.recording ? Theme.recordLight : Theme.accent }
        Caption { visible: soundmap.liveOn && !field.spatial; text: "correlation" }
        Caption {
            visible: soundmap.liveOn && !field.spatial
            objectName: "correlationValue"
            font.family: Theme.mono.name
            Layout.preferredWidth: 52
            text: field.correlation
            color: soundmap.recording ? Theme.recordWarm : Theme.selected
        }
        Caption { visible: soundmap.liveOn && field.spatial; text: "output"; color: soundmap.recording ? Theme.recordWarm : Theme.selected }
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: window.narrow ? 7 : 10
        spacing: window.narrow ? 2 : 4
        RowLayout {
            id: header
            Layout.fillWidth: true
            spacing: window.tight ? 1 : window.narrow ? 3 : 8
            opacity: 1-.5*window.presetDepth
            ActionButton {
                id: sourceButton
                opacity: window.backgroundInk
                ink: Theme.inputInk
                objectName: "sourceButton"
                Accessible.name: "choose source"
                Accessible.description: sourceLabel.text
                chosen: sources.visible
                implicitWidth: leftPadding + Math.ceil(sourceMeasure.advanceWidth) + rightPadding
                TextMetrics {
                    id: sourceMeasure
                    text: sourceLabel.text
                    font.family: Theme.serif.name
                    font.pixelSize: sourceLabel.font.pixelSize
                    font.bold: true
                }
                Layout.minimumWidth: 74
                Layout.fillWidth: true
                Layout.maximumWidth: Math.min(implicitWidth,window.width*.29 + 52)
                onClicked: sources.open()
                ToolTip.visible: !sources.visible && (hovered || visualFocus)
                ToolTip.text: sourceLabel.truncated ? sourceLabel.text : "choose source"
                ToolTip.delay: 600
                contentItem: Item {
                    Text {
                        id: sourceLabel
                        objectName: "sourceLabel"
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        text: soundmap.liveOn || !soundmap.sourceName ? "source" : soundmap.sourceName
                        textFormat: Text.PlainText
                        font.family: Theme.serif.name
                        font.pixelSize: window.tight ? 16 : 18
                        elide: window.tight ? Text.ElideRight : Text.ElideMiddle
                        color: sourceButton.visualFocus ? Theme.light : sourceButton.tint
                        font.bold: sourceButton.visualFocus
                    }
                }
            }
            ActionButton {
                opacity: window.backgroundInk
                text: "stop live"
                visible: soundmap.liveOn
                enabled: !soundmap.working
                chosen: true
                onClicked: soundmap.live()
            }
            Item { Layout.fillWidth: true }
            ActionButton {
                id: guideButton
                objectName: "guideButton"
                implicitWidth: 36
                chosen: guide.projecting
                Accessible.name: "gesture guide"
                ToolTip.visible: !guide.visible && (hovered || visualFocus)
                ToolTip.text: "guide"
                ToolTip.delay: 600
                onClicked: guide.open()
                contentItem: Canvas {
                    id: guideTriangle
                    objectName: "guideTriangle"
                    readonly property real base: 7.5
                    property color ink: Theme.mix(guideButton.tint,Theme.accent,turn)
                    readonly property real turn: guide.progress
                    onTurnChanged: requestPaint()
                    onInkChanged: requestPaint()
                    onWidthChanged: requestPaint()
                    onHeightChanged: requestPaint()
                    scale: 1 + .16 * Math.max(turn, guideButton.emphasis)
                    onPaint: {
                        const c = getContext("2d")
                        c.reset()
                        c.translate(width/2, height/2)
                        // vinylseek pivots around the midpoint of the diagonal.
                        c.rotate(Math.PI/2 * turn)
                        c.beginPath()
                        c.moveTo(-8.5, -base)
                        c.lineTo(8.5, base)
                        c.lineTo(-8.5, base)
                        c.closePath()
                        c.fillStyle = ink
                        c.fill()
                    }
                }
            }
            LayoutItemProxy { target: viewControls }
            Item { Layout.fillWidth: true }
            ActionButton {
                id: controlsButton
                // Align the resting square with the slider labels when space allows.
                // The stacked bank spans the page, so keep a compact header gap.
                Layout.rightMargin: window.tight ? (soundmap.liveOn ? 20 : 88) : Math.max(20, (stage.stacked ? Math.min(254, stage.width*.34) : controls.width)
                    - implicitWidth/2 - settings.implicitWidth
                    - header.spacing + 8)
                objectName: "controlsButton"
                implicitWidth: window.tight ? 36 : 40
                checkable: true
                checked: true
                chosen: checked
                Accessible.name: "sliders"
                Accessible.description: checked ? "hide sliders" : "show sliders"
                ToolTip.visible: !guide.visible && (hovered || visualFocus)
                ToolTip.text: checked ? "hide sliders" : "show sliders"
                ToolTip.delay: 600
                // One position drives the disclosure through all rows.
                // Reversing reuses the current pose, including a partial row.
                property real progress: 1
                property bool preview: false
                onHoveredChanged: if (!hovered && !visualFocus) preview = false
                onToggled: {
                    preview = checked
                    sliderTurn.stop()
                    const end = checked ? 1 : 0
                    if (window.motion) {
                        sliderTurn.to = end
                        sliderTurn.duration = Math.round(440 * Math.abs(end - progress))
                        sliderTurn.start()
                    } else progress = end
                }
                NumberAnimation { id: sliderTurn; target: controlsButton; property: "progress" }
                Keys.onEscapePressed: event => {
                    event.accepted = checked
                    if (checked) click()
                }
                contentItem: Item {}
            }
            ActionButton {
                id: settings
                opacity: window.backgroundInk
                objectName: "settings"
                Accessible.name: "themes"
                ToolTip.visible: !themes.visible && (hovered || visualFocus)
                ToolTip.text: "themes"
                ToolTip.delay: 600
                chosen: themes.visible
                implicitWidth: 36
                onClicked: themes.open()
                contentItem: Shape {
                    id: insignia
                    objectName: "settingsMark"
                    property real charge: themes.visible ? 1 : 0
                    Behavior on charge {
                        enabled: window.motion
                        NumberAnimation { id: chargeTurn; duration: 210; easing.type: Easing.InOutQuad }
                    }
                    function stripe(index) {
                        const q=Math.min(1,Math.max(0,(charge-index*.119)/.405))
                        const hold=.33+.67*Math.pow(index/5,2)
                        const ink=settings.visualFocus && !themes.visible ? Theme.accent : settings.tint
                        const base=Theme.mix(ink,Theme.accent,q*hold)
                        return Theme.mix(base,Theme.light,.8*Math.sin(q*Math.PI))
                    }
                    ShapePath {
                        strokeColor: "transparent"
                        fillColor: insignia.stripe(5)
                        PathSvg { path: "M12.00 1.68 12.69 3.84 11.49 3.29Z" }
                    }
                    ShapePath {
                        strokeColor: "transparent"
                        fillColor: insignia.stripe(4)
                        PathSvg { path: "M11.36 3.69 12.86 4.37 13.42 6.12 10.95 4.99Z" }
                    }
                    ShapePath {
                        strokeColor: "transparent"
                        fillColor: insignia.stripe(3)
                        PathSvg { path: "M10.82 5.39 13.59 6.66 14.27 8.79 10.31 6.98Z" }
                    }
                    ShapePath {
                        strokeColor: "transparent"
                        fillColor: insignia.stripe(2)
                        PathSvg { path: "M10.18 7.38 14.44 9.33 15.29 11.99 9.55 9.37Z" }
                    }
                    ShapePath {
                        strokeColor: "transparent"
                        fillColor: insignia.stripe(1)
                        PathSvg { path: "M9.42 9.77 15.46 12.53 15.66 13.13 16.13 13.13 16.13 15.50 7.87 15.50 7.87 13.13 8.34 13.13 8.69 12.05 13.21 14.12 13.21 13.66 8.82 11.65Z" }
                    }
                    ShapePath {
                        strokeColor: "transparent"
                        fillColor: insignia.stripe(0)
                        PathSvg { path: "M8.31 15.50 10.87 15.50 10.87 15.92 10.91 16.27 11.10 16.65 11.41 16.90 12.04 17.03 12.67 16.90 12.96 16.65 13.17 16.27 13.22 15.89 15.69 15.89 15.69 18.09 15.41 18.49 14.97 18.95 14.37 19.41 13.49 19.87 12.54 20.10 12.34 20.13 12.34 21.28 11.29 21.28 10.51 21.01 9.70 20.56 9.19 20.10 8.82 19.64 8.56 19.18 8.40 18.72 8.31 18.09Z" }
                    }
                }
            }
        }
        Item {
            id: stage
            Layout.fillWidth: true
            Layout.fillHeight: true
            // Measure the two resting frames, then glide between them.
            // Re-fitting a square on each tick changes speed abruptly when
            // the shorter dimension switches from width to height.
            readonly property real reserved: window.ease(controlsButton.progress)
            readonly property real fullHeight: window.foldsHint ? transportRow.y - y - parent.spacing : height
            readonly property real bankHeight: fullHeight - (window.foldsHint ? 20 + parent.spacing : 0)
            readonly property bool stacked: bankHeight < (field.spatial ? 366 : 464) || bankHeight > width
            readonly property real inset: stacked ? 0 : controls.width+8
            readonly property real topInset: stacked ? Math.max(controls.height,controls.unifiedStack)+3 : 0
            readonly property real square: Math.floor(Math.min(width-inset,bankHeight-topInset))
            readonly property real expandedHeight: Math.floor(Math.min(width,fullHeight))
            readonly property real expandedWidth: Math.floor(Math.min(width,expandedHeight*1.5))
            function between(wide, compact) { return wide + (compact-wide)*reserved }
            SoundField {
                id: field
                focusAvailable: !window.sheetFocus && !saveButton.receiving
                gliding: controlsButton.progress > 0 && controlsButton.progress < 1
                width: Math.max(1,stage.between(stage.expandedWidth,stage.square))
                height: Math.max(1,stage.between(stage.expandedHeight,stage.square))
                x: stage.between(Math.round((stage.width-stage.expandedWidth)/2),
                                 Math.round((stage.width-stage.inset-stage.square)/2))
                y: stage.between(Math.round((stage.fullHeight-stage.expandedHeight)/2),
                                 Math.round((stage.bankHeight+stage.topInset-stage.square)/2))
                opacity: (1 - .935 * Math.min(1,guide.progress*2.4)) * (1 - Math.max((window.narrow ? .94 : .86) * window.presetDepth,
                                      .91 * window.menuDepth))
                dragSpan: window.dragSpan
                quiet: Math.max(window.presetDepth, window.menuDepth, guide.progress)
                sliderMoving: {
                    if (roomSize.dragging || (explanation.visible && explanation.surfaces)) return true
                    const row=controls.focusedRow
                    return !!row && row.dragging && row!==materialRow &&
                           (row.region==="source" || row.region==="walls")
                }
                sourcePointed: controls.pointsAt("source")
                widthPointed: spreadRow.hovered ? "spread" : stereoRow.hovered ? "stereo" :
                              orderRow.hovered ? "order" : ""
                widthDragging: spreadRow.dragging || stereoRow.dragging || orderRow.dragging
                widthEditing: spreadRow.editing ? "spread" : stereoRow.editing ? "stereo" :
                              orderRow.editing ? "order" : ""
                wallPointed: controls.pointsAt("walls")
                listenerPointed: controls.pointsAt("focus")
                wingPointed: controls.pointsAt("wing")
                depthPointed: controls.pointsAt("depth")
                breadthPointed: controls.pointsAt("breadth")
                // A visible meter follows audio even while another app has focus.
                waveMotion: !window.reduced
                motion: window.motion
            }
            GridLayout {
                id: controls
                function pointsAt(region) {
                    for (const row of children)
                        if (row.region === region && row.pointing) return true
                    return false
                }
                objectName: "sliderBank"
                HoverHandler { id: overRows }
                property Item lastRow
                // A grabbed thumb owns the pointer even over another row.
                // Map gestures with several linked rows keep their group response.
                readonly property Item focusedRow: {
                    let first = null
                    let linkedRow = null
                    let count = 0
                    for (const row of children) {
                        if (!row.visible || !row.region) continue
                        if (!first) first = row
                        if (row.dragging) return row
                        if (row.linked) { linkedRow = row; ++count }
                    }
                    if (lastRow && lastRow.visible && lastRow.pointing) return lastRow
                    for (const row of children)
                        if (row.visible && row.editing) return row
                    if (overRows.hovered && lastRow && lastRow.visible) return lastRow
                    if (count === 1) return linkedRow
                    if (controlsButton.preview && (controlsButton.hovered || controlsButton.activeFocus))
                        return lastRow && lastRow.visible ? lastRow : first
                    return null
                }
                // Parallel rows respond together, starting at the upper edge.
                function phaseAt(top, extent) {
                    const depth = (top + extent/2) / Math.max(1, height)
                    return Math.min(1, Math.max(0, (controlsButton.progress - .35*depth)/.65))
                }
                visible: controlsButton.progress > 0
                enabled: controlsButton.checked && controlsButton.progress > .5
                anchors.right: parent.right
                y: stage.stacked ? 0 : Math.max(0, (parent.height-height-presetButton.height)/2)
                width: stage.stacked ? parent.width-12 : Math.round(Math.max(184,Math.min(320,(stage.width-stage.bankHeight)*.65)))
                opacity: Math.max(0,1-6*window.presetDepth)*window.guideFade*
                         window.ease((controlsButton.progress-.5)/.32) * (stage.stacked ? 1-window.menuDepth : 1)
                columns: stage.stacked ? (window.width >= 1080 ? 6 : window.width >= 720 ? 4 : 3) : 1
                columnSpacing: stage.stacked ? 18 : 10
                // A full bank needs room for twelve dials and four titles.
                readonly property bool headings: !stage.stacked && stage.bankHeight >= (!field.spatial ? 560 : field.combined ? 470 : 415)
                property int group: 0
                readonly property real unifiedStack: soundmap.unifiedView && stage.stacked ?
                    groupPicker.implicitHeight+rowSpacing+
                    Math.ceil((soundmap.microRoom ? 9 : 10)/columns)*(placementRow.implicitHeight+rowSpacing) : 0
                rowSpacing: stage.stacked ? 1 : Math.min(5, Math.max(0, (stage.bankHeight-(!field.spatial ? 640 : field.combined ? 630 : 500))/15))
                component GroupTitle: Heading {
                    visible: controls.headings && !soundmap.unifiedView
                    Layout.topMargin: stage.bankHeight < 550 ? 2 : 6
                    opacity: window.ease(controls.phaseAt(y, height) * 2)
                }
                RowLayout {
                    id: groupPicker
                    visible: soundmap.unifiedView
                    Layout.columnSpan: controls.columns
                    Layout.fillWidth: true
                    spacing: 0
                    Repeater {
                        model: ["image", "room", "mix"]
                        ActionButton {
                            required property int index
                            required property string modelData
                            objectName: "sliders-" + modelData
                            text: modelData
                            chosen: index === controls.group
                            Layout.fillWidth: true
                            onClicked: controls.group = index
                        }
                    }
                }
                FieldRow {
                    id: placementRow
                    visible: soundmap.unifiedView && controls.group === 0
                    Layout.fillWidth: true
                    label: "placement"; high: 100; unit: "%"
                    region: "depth"
                    linked: field.contact === "depth"
                    definition: "Raises the spatial placement from stereo at 0% to full 3D at 100%."
                    amount: soundmap.placementAmount*100
                    entryPrecision: 2
                    onEdited: n => soundmap.setPlacementAmount(n/100)
                }
                GroupTitle { text: "placement"; color: Theme.placementInk; Layout.topMargin: 0 }
                Repeater {
                    model: ["azimuth","elevation","distance"]
                    FieldRow {
                        required property int index
                        required property string modelData
                        visible: field.spatial && (index!==2 || !soundmap.microRoom) && (!soundmap.unifiedView || controls.group===0)
                        Layout.fillWidth: true
                        region: "source"
                        label: modelData
                        definition: [
                            "Turns the source around you. At 0° it’s straight ahead, at 90° to your right and at ±180° behind you.",
                            "Raises or lowers the source. At 0° it’s level with your ears. Positive angles move it above you.",
                            "Moves the source closer or farther away. Farther sounds arrive later and quieter."
                        ][index]
                        low: [-180,-90,1][index]
                        high: [180,90,6][index]
                        step: index===2 ? .01 : 1
                        notch: index===2 ? .05 : 1
                        distanceScale: index===2
                        sequence: index
                        linked: (!field.adjusting && field.contact==="source") || field.adjusting===(index===1 ? "height" : "source")
                        unit: index===2 ? "m" : "°"
                        hue: Theme.accent
                        amount: soundmap.placement[index]
                        onEdited: n => soundmap.setPlacement(index,n)
                    }
                }
                FieldRow {
                    visible: soundmap.unifiedView ? controls.group===2 : !soundmap.binaural
                    Layout.fillWidth: true
                    linked: field.contact==="source"
                    region: "source"
                    label: "pan"; low: -100; high: 100; unit: "%"
                    definition: "Moves the image by mixing the far channel into the near one. Zero keeps it centered."
                    hue: Theme.accent
                    amount: soundmap.position*100
                    onEdited: n => soundmap.setPan(n/100)
                }
                component MatrixRow: FieldRow {
                    required property int slotIndex
                    visible: soundmap.unifiedView ? controls.group===(slotIndex===0 ? 0 : 2) : !field.spatial
                    Layout.fillWidth: true
                    region: soundmap.unifiedView && slotIndex!==0 ? "mix" :
                            slotIndex===3 ? "source" : slotIndex===1 ? "focus" : "wing"
                    hue: subjectInk
                    linked: slotIndex===0 && field.contact==="wing" || slotIndex===1 && field.contact==="listen"
                    readonly property bool trim: slotIndex===1 || slotIndex===2
                    readonly property real factor: trim || logarithmic ? 1 : 100
                    label: [soundmap.unifiedView ? "final width" : "width","center","sides","balance","bass focus","low width","mid width","high width"][slotIndex]
                    definition: [
                        "Scales the difference between the channels, including reflections. 100% keeps it intact. Zero folds it to mono before pan and balance.",
                        "Adjusts the sound shared by both channels, including the room. Hold the crescent to check the final mono mix.",
                        "Adjusts the difference in the recording before adding the room and breadth. At 0 dB it passes unchanged.",
                        "Turns down one output without sending it to the other. Zero leaves both at full level.",
                        "Narrows bass below this frequency after pan and balance. Set it to zero to leave the bass alone.",
                        "Scales the difference below 180 Hz. Bass focus narrows the very lowest notes afterward.",
                        "Scales the difference between 180 Hz and 2.5 kHz. The bands overlap gradually.",
                        "Scales the difference above 2.5 kHz. Hold the crescent to hear what survives in mono."
                    ][slotIndex]
                    logarithmic: slotIndex===4
                    low: trim ? -24 : slotIndex===3 ? -100 : 0
                    high: trim ? 6 : logarithmic ? 500 : slotIndex===3 ? 100 : 200
                    unit: trim ? "dB" : logarithmic ? "Hz" : "%"
                    step: trim ? .1 : 1
                    notch: 1
                    amount: soundmap.matrix[slotIndex]*factor
                    onEdited: n => soundmap.setMatrix(slotIndex,n/factor)
                }
                MatrixRow { slotIndex: 3 }
                MatrixRow { slotIndex: 1 }
                MatrixRow { slotIndex: 2 }
                GroupTitle { text: "space"; color: Theme.roomInk }
                FieldRow {
                    visible: soundmap.microRoom && (!soundmap.unifiedView || controls.group===1)
                    Layout.fillWidth: true
                    region: "walls"
                    label: soundmap.microRoom ? "room size" : "linked size"
                    definition: "Scales the room and source distance together. A larger room spreads the reflections farther apart."
                    low: 2; high: 2*soundmap.maxWallDistance; step: .01; notch: .1; unit: "m"
                    amount: 2*field.wallDistance
                    linked: field.contact==="walls"
                    onEdited: n => soundmap.editWall(field.face,n/2,field.material)
                }
                FieldRow {
                    visible: soundmap.unifiedView ? controls.group===1 : soundmap.microRoom
                    Layout.fillWidth: true
                    region: "walls"
                    label: "reflections"
                    linked: field.contact==="reflections"
                    definition: "Adjusts the level of all six reflections together. The direct sound stays at the same level."
                    low: -25; high: 20; step: .1; notch: 1; unit: "dB"
                    amount: soundmap.reflectionDb
                    onEdited: n => soundmap.setReflectionDb(n)
                }
                FieldRow {
                    Layout.fillWidth: true
                    region: soundmap.unifiedView ? "breadth" : "walls"
                    visible: soundmap.unifiedView ? controls.group===0 : !soundmap.microRoom
                    linked: soundmap.unifiedView ? field.contact==="breadth" : !field.six && field.contact==="walls"
                    label: field.combined && !soundmap.unifiedView ? "room width" : "breadth"; high: 100; unit: "%"
                    definition: soundmap.matrixActive ? "Adds a short, diffused echo of the center with opposite signs on the two sides. This gives even mono recordings breadth." : !field.combined ?
                        "Sets how much width is added. Raising room shifts the effect from stereo widening toward reflections." :
                        field.six ? "Controls the strength of reflections. Use the distance in metres to move the surfaces." :
                        "Moves the two side walls and changes the strength of their reflections."
                    amount: soundmap.breadth*100
                    onEdited: n => soundmap.setMap(n/100,soundmap.room)
                }
                FieldRow {
                    Layout.fillWidth: true
                    region: "walls"
                    visible: soundmap.unifiedView ? controls.group===1 : !soundmap.microRoom
                    linked: !field.six && field.contact==="walls"
                    sequence: 1
                    label: "room"; high: 100; unit: "%"
                    definition: soundmap.matrixActive ? "Sets how much reflected sound joins the direct signal. Width shapes both together." : field.combined ?
                        "Sets how much reflected sound you hear. Both room and room width need to be above zero for reflections." :
                        "Blends stereo widening with room reflections. Raise it to hear more reflections and less widening."
                    amount: soundmap.room*100
                    onEdited: n => soundmap.setMap(soundmap.breadth,n/100)
                }
                FieldRow {
                    id: distanceRow
                    visible: soundmap.wallCount > 0 && !soundmap.microRoom && (!soundmap.unifiedView || controls.group===1)
                    Layout.fillWidth: true
                    region: "walls"
                    label: "wall distance"
                    choice: field.separate ? field.faceName : "linked"
                    choiceHint: field.separate ? "only this surface changes  ·  click the name to choose another" :
                                "six surfaces share distance and material  ·  click linked to pick one"
                    definition: "Farther surfaces return sound later. Adjust a distance here to separate the surfaces, or click a name to select it on the map."
                    low: 1; high: soundmap.maxWallDistance; step: .01; notch: .05; unit: "m"
                    amount: field.wallDistance
                    linked: field.six && field.contact==="walls"
                    onEdited: n => soundmap.editWall(field.face,n,field.material)
                }
                FieldRow {
                    id: materialRow
                    visible: !soundmap.unifiedView || controls.group===1
                    Layout.fillWidth: true
                    sequence: 2
                    region: "walls"
                    linked: field.contact==="softness" || (!field.adjusting && field.contact==="walls")
                    choice: field.six ? field.materialLabel(field.material,true) : "two walls"
                    definition: field.six ?
                        "Changes the tone of reflections by blending surface materials, from glass at 0% to drapes at 100%." :
                        "Softens the high frequencies in reflections from both walls. Choose a surface below to switch to the six-surface room."
                    label: "wall softness"; high: 100; unit: "%"
                    tintLabel: field.six
                    hue: field.wallInk
                    amount: field.material*100
                    onEdited: n => field.setMaterial(n/100)
                }
                GroupTitle { text: "listening"; color: Theme.listeningInk }
                FieldRow {
                    objectName: "focusAmount"
                    visible: soundmap.unifiedView ? controls.group===0 : soundmap.binaural
                    Layout.fillWidth: true
                    region: "focus"
                    linked: field.contact==="focus"
                    label: "focus"
                    definition: "Controls how strongly the selected head shapes the sound at each ear. Raise it to bring out more directional detail."
                    high: 100; unit: "%"
                    amount: soundmap.focus*100
                    onEdited: n => soundmap.setFocus(n/100)
                }
                GroupTitle { text: "widening"; color: Theme.widthInk }
                MatrixRow { slotIndex: 0 }
                MatrixRow { slotIndex: 5 }
                MatrixRow { slotIndex: 6 }
                MatrixRow { slotIndex: 7 }
                MatrixRow { slotIndex: 4 }
                FieldRow {
                    Layout.fillWidth: true
                    region: "walls"
                    visible: !soundmap.unifiedView || controls.group===2
                    linked: field.adjusting==="cutoff"
                    label: "low bypass"; high: 20000; unit: "Hz"
                    definition: field.combined ?
                        "Keeps frequencies below this point out of the added stereo width. Raise it to leave more bass untouched." :
                        "Reduces widening and reflections below this frequency. Set it to zero to include the full range."
                    logarithmic: true
                    amount: soundmap.cutoff
                    onEdited: n => soundmap.setScene(n,soundmap.position)
                }
                FieldRow {
                    visible: field.combined && (!soundmap.unifiedView || controls.group===0)
                    Layout.fillWidth: true
                    id: spreadRow
                    region: "spread"
                    linked: field.contact==="spread"
                    label: field.spreadLabel; high: 180; unit: "°"
                    definition: soundmap.microRoom ? "Spreads the two sources equally in azimuth. They draw closer together as they approach the top or bottom of the sphere." :
                                "Sets the angle between the left and right sources. They spread apart equally while their midpoint stays in place."
                    hue: Theme.accent
                    amount: soundmap.emitterAngle
                    onEdited: n => { soundmap.setEmitterAngle(n); field.widthStep("spread") }
                }
                FieldRow {
                    visible: field.combined && (!soundmap.unifiedView || controls.group===0)
                    Layout.fillWidth: true
                    id: stereoRow
                    region: "stereo"
                    linked: field.contact==="stereo"
                    label: field.wideningLabel; high: field.stereoScale; unit: "%"
                    definition: "Widens the stereo image by mixing in a delayed signal. Above 100%, only the delay increases."
                    entryPrecision: 3
                    amount: soundmap.stereoWidth*high
                    onEdited: n => { soundmap.setStereoWidth(n/high); field.widthStep("stereo") }
                }
                FieldRow {
                    id: orderRow
                    region: "order"
                    linked: field.contact==="order"
                    visible: field.combined && (!soundmap.unifiedView || controls.group===0)
                    Layout.fillWidth: true
                    label: field.orderLabel
                    definition: "At 0%, widening happens before 3D placement. At 100%, it happens afterward. Values in between blend the two."
                    high: 100; unit: "%"
                    amount: soundmap.widthOrder*100
                    onEdited: n => { soundmap.setWidthOrder(n/100); field.widthStep("order") }
                }
            }
            // The last row shares the bank's disclosure, even when the
            // stacked layout places it in the corner beside the hint.
            ActionButton {
                id: presetButton
                objectName: "presets"
                text: "presets"
                width: 90
                chosen: presets.visible
                visible: controls.visible
                enabled: controls.enabled
                readonly property bool pointed: enabled && !presets.visible && (hovered || visualFocus)
                Accessible.description: presets.visible ? "close presets" : "open presets"
                anchors.right: parent.right
                height: 32
                readonly property bool footer: !window.inlineHint && (stage.stacked || controls.height+height>stage.bankHeight)
                y: footer ? stage.bankHeight-6 : stage.stacked ? stage.bankHeight-height :
                   Math.max(controls.y+controls.height, Math.min(360, stage.bankHeight-height))
                opacity: window.guideFade * window.ease((controlsButton.progress-.5)/.5)
                onClicked: presets.open()
                Keys.onUpPressed: presets.open()
            }
        }
        LayoutItemProxy {
            target: fieldHint
            visible: !window.inlineHint
            Layout.fillWidth: true
            // Fade the hint in its slot. Relayout of the entire column
            // on every tick interrupts the map, especially during live use.
            Layout.minimumHeight: 0
            Layout.maximumHeight: 20
            opacity: window.foldsHint ? window.ease((controlsButton.progress-.5)/.32) : 1
            Layout.rightMargin: presetButton.visible && presetButton.footer ? presetButton.width+28 : 0
        }
        RowLayout {
            id: transportRow
            opacity: (1-window.presetDepth)*window.guideFade
            Layout.fillWidth: true
            spacing: window.tight ? 1 : 5
            ActionButton {
                visible: !soundmap.liveOn
                id: transport
                objectName: "transport"
                Accessible.name: soundmap.playing ? "pause" : "play"
                implicitWidth: 38
                contentItem: Canvas {
                    scale: 1 + .16 * transport.emphasis
                    property color paintInk: transport.visualFocus ? Theme.accent : transport.tint
                    property real progress: soundmap.playing ? 1 : 0
                    Behavior on progress { enabled: window.motion; NumberAnimation { duration: 160 } }
                    onPaintInkChanged: requestPaint()
                    onProgressChanged: requestPaint()
                    onPaint: {
                        const c = getContext("2d")
                        c.reset()
                        c.translate((width-26)/2,(height-26)/2)
                        c.fillStyle = paintInk
                        const t = progress
                        function part(left,right,l,r) {
                            c.beginPath()
                            c.moveTo(left,13-l); c.lineTo(right,13-r)
                            c.lineTo(right,13+r); c.lineTo(left,13+l)
                            c.closePath(); c.fill()
                        }
                        if (t === 0) part(5,24,10,0)
                        else {
                            part(5,14.5-3.5*t,10,5+5*t)
                            part(14.5+.5*t,24-3*t,5+5*t,10*t)
                        }
                    }
                }
                enabled: soundmap.canPlay
                chosen: soundmap.playing
                onClicked: soundmap.play()
            }
            DialRow {
                visible: !soundmap.liveOn
                Layout.leftMargin: window.tight ? 1 : 9
                label: "start"; unit: "s"; high: 86400; numericOnly: true
                amount: soundmap.start
                onEdited: n => soundmap.setPassage(n,soundmap.wholeSong ? 0 : soundmap.length)
            }
            DialRow {
                // Below one second the scene plays on to the end of the song.
                visible: !soundmap.liveOn
                Layout.leftMargin: window.tight ? 1 : 9
                label: "loop"; unit: "s"; high: 30; numericOnly: true
                zero: "all"
                amount: soundmap.wholeSong ? 0 : soundmap.length
                onEdited: n => soundmap.setPassage(soundmap.start,n)
            }
            Item { visible: !soundmap.liveOn && !window.inlineHint; Layout.fillWidth: true }
            LayoutItemProxy { target: fieldHint; visible: !soundmap.liveOn && window.inlineHint; Layout.fillWidth: true }
            ActionButton {
                id: recordButton
                objectName: "recordLive"
                visible: soundmap.liveOn
                enabled: soundmap.canRecord
                text: soundmap.recordLabel
                Accessible.name: soundmap.recording ? "stop recording" : text
                Accessible.description: "WAV in " + soundmap.recordingLocation + "  ·  right-click to choose the default folder"
                implicitWidth: 130
                leftPadding: 20
                rightPadding: 4
                Rectangle {
                    objectName: "recordingDot"
                    visible: soundmap.recording
                    width: 9; height: 9; radius: 4.5
                    color: Theme.recordLight
                    anchors.verticalCenter: parent.verticalCenter
                    x: Math.max(2, recordButton.contentItem.x +
                                (recordButton.contentItem.width-recordButton.contentItem.implicitWidth)/2 - 17)
                }
                onClicked: soundmap.record()
                TapHandler {
                    acceptedButtons: Qt.RightButton
                    onTapped: recordFolder.choose()
                }
                Keys.onMenuPressed: recordFolder.choose()
                Keys.onPressed: event => {
                    if (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)) {
                        recordFolder.choose()
                        event.accepted = true
                    }
                }
            }
            ActionButton {
                id: monoButton
                objectName: "mono"
                text: "mono"
                implicitWidth: window.tight ? 56 : 66
                leftPadding: 4
                rightPadding: 4
                enabled: soundmap.liveOn || soundmap.canPlay
                chosen: soundmap.mono
                Accessible.description: "Hold for mono. Right-click or press M to keep mono or release it."
                Accessible.checkable: true
                Accessible.checked: soundmap.monoLatched
                TapHandler {
                    acceptedButtons: Qt.RightButton
                    onTapped: soundmap.latchMono(!soundmap.monoLatched)
                }
                Keys.onPressed: event => {
                    if (event.key===Qt.Key_M && !event.isAutoRepeat) {
                        soundmap.latchMono(!soundmap.monoLatched)
                        event.accepted=true
                    }
                }
                onPressedChanged: if (soundmap) soundmap.setMono(pressed && enabled)
                onEnabledChanged: if (soundmap && !enabled) soundmap.latchMono(false)
                Keys.onEscapePressed: soundmap.latchMono(false)
                Connections {
                    target: window
                    function onHostActiveChanged() { if (soundmap && !window.hostActive) soundmap.setMono(false) }
                }
            }
            ComparisonButton {
                id: original
                objectName: "original"
                text: "original"
                purpose: "hear the source without spatial effects"
                chosen: soundmap.bypassed
                onClicked: soundmap.original()
            }
            ActionButton {
                // Writes what plays now, at the level it plays.
                id: saveButton
                readonly property bool receiving: visible && !window.sheetFocus && !field.adjusting &&
                    (hovered || pressed || (visualFocus && !field.contact && !controls.focusedRow)) &&
                    !soundmap.audioSaved
                objectName: "saveAudio"
                implicitWidth: 40
                Accessible.name: "save audio"
                Accessible.description: soundmap.saving ? soundmap.note :
                                        soundmap.audioSaved ? "audio saved" : "save as WAV"
                ToolTip.visible: !saveAudio.visible && (hovered || visualFocus)
                ToolTip.text: "save audio"
                ToolTip.delay: 500
                visible: !soundmap.liveOn
                enabled: soundmap.canSave
                ink: Theme.accent
                onClicked: saveAudio.open()
                contentItem: SaveMark {
                    filled: saveButton.receiving
                    ink: saveButton.visualFocus ? Theme.light : saveButton.tint
                    motion: window.motion && !guide.visible && !presets.visible &&
                            !themes.visible && !setup.visible && !failure.visible && !saveAudio.visible
                }
            }
            Item { visible: soundmap.liveOn && !window.inlineHint; Layout.fillWidth: true }
            LayoutItemProxy { target: fieldHint; visible: soundmap.liveOn && window.inlineHint; Layout.fillWidth: true }
            LayoutItemProxy { target: liveLegend; visible: soundmap.liveOn }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: soundmap.liveOn
            spacing: window.tight ? 1 : 5
            opacity: (1-window.presetDepth)*window.guideFade
            SaveMark {
                objectName: "takeSaved"
                visible: !!soundmap.recordedFile
                saved: visible
                Layout.preferredWidth: 24
                Layout.preferredHeight: 24
                ink: Theme.accent
                motion: window.motion && !recordFolder.visible && !failure.visible
            }
            Caption {
                objectName: "liveConnection"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.maximumWidth: Math.ceil(implicitWidth) + 1
                font.pixelSize: window.tight ? 13 : 14
                text: soundmap.recordedFile || soundmap.note
                color: Theme.text
                wrapMode: Text.NoWrap
                maximumLineCount: 1
                elide: Text.ElideMiddle
                ToolTip.visible: truncated && noteHover.hovered
                ToolTip.text: text
                HoverHandler { id: noteHover }
            }
            ActionButton {
                visible: !!soundmap.recordedFile
                text: "show folder"
                onClicked: Qt.openUrlExternally(soundmap.savedFolder)
            }
            ActionButton {
                objectName: "timingAction"
                text: "timing"
                chosen: diagnostics.visible
                Accessible.description: soundmap.liveTiming
                onClicked: diagnostics.open()
            }
            Caption {
                objectName: "liveTimingReadout"
                font.family: Theme.mono.name
                font.pixelSize: window.tight ? 12 : 13
                text: soundmap.liveTimingSummary || soundmap.liveTiming
                Layout.preferredWidth: Math.ceil(implicitWidth) + 1
                Layout.maximumWidth: window.width * (soundmap.recordedFile ? .36 : .5)
                wrapMode: Text.NoWrap
                elide: Text.ElideLeft
                ToolTip.visible: timingHover.hovered && !!soundmap.liveTiming
                ToolTip.text: soundmap.liveTiming
                HoverHandler { id: timingHover }
            }
            Item { Layout.fillWidth: true; Layout.preferredWidth: 0 }
        }
    }

    Sheet {
        id: diagnostics
        height: timingColumn.implicitHeight + 2*padding
        ColumnLayout {
            id: timingColumn
            anchors.fill: parent
            Heading { text: "timing"; color: Theme.inputInk; visible: !!soundmap.liveTiming }
            Caption { Layout.fillWidth: true; font.family: Theme.mono.name; text: soundmap.liveTiming; visible: !!text }
            Heading { text: "waves"; color: Theme.placementInk }
            Caption { Layout.fillWidth: true; text: !field.spatial ? "The louder channel draws brighter lines. They fan apart as the channels differ. Correlation near +1 means the channels move together. Sustained negative values suggest cancellation in mono. Hold the crescent to check." : "Louder audio reaches farther. Waves lean toward the louder channel and broaden with stereo spread." }
            Heading { text: "processing"; color: Theme.widthInk }
            Caption {
                Layout.fillWidth: true
                text: soundmap.reportsUnderruns
                    ? "An underrun means the output stream ran out of audio. A slow block alone can still play on time."
                    : "A slow block exceeded its processing time. This input does not report output underruns."
            }
            ActionButton { text: "close"; onClicked: diagnostics.close() }
        }
    }
    Sheet {
        id: themes
        objectName: "themesSheet"
        // Leave the upright mark exposed while the palette owns input.
        Overlay.modal: Item {
            readonly property color veil: Qt.rgba(Theme.page.r,Theme.page.g,Theme.page.b,.96)
            readonly property real edge: header.parent.x+header.x+settings.x
            readonly property real markBottom: header.parent.y+header.y+settings.y+settings.height
            Rectangle { width: parent.edge; height: parent.height; color: parent.veil }
            Rectangle {
                x: parent.edge; y: parent.markBottom
                width: parent.width-x; height: parent.height-y
                color: parent.veil
            }
        }
        height: themeColumn.implicitHeight+2*padding
        property Item selection
        onAboutToShow: {
            if (!selection) selection=paletteChoices.itemAt(Object.keys(Theme.palettes).indexOf(Theme.name))
        }
        onClosed: settings.forceActiveFocus(Qt.PopupFocusReason)
        component ThemeChoice: ActionButton {
            required property string modelData
            text: modelData
            onVisualFocusChanged: if (visualFocus) themes.selection=this
            onClicked: themes.selection=this
        }
        ColumnLayout {
            id: themeColumn
            width: parent.width
            spacing: 2
            Heading { text: "palette"; color: Theme.placementInk; Layout.leftMargin: 11 }
            Flow {
                Layout.fillWidth: true
                spacing: 2
                Repeater {
                    id: paletteChoices
                    model: Object.keys(Theme.palettes)
                    ThemeChoice {
                        objectName: "theme-" + modelData
                        chosen: Theme.name === modelData
                        onClicked: Theme.settings.colourway = modelData
                    }
                }
            }
            Heading { text: "shape"; color: Theme.roomInk; Layout.leftMargin: 11 }
            Flow {
                Layout.fillWidth: true
                spacing: 2
                Repeater {
                    model: Theme.shapes
                    ThemeChoice {
                        objectName: "shape-" + modelData
                        Accessible.name: modelData + " soundmap"
                        chosen: Theme.shape === modelData
                        onClicked: Theme.settings.shape = modelData
                    }
                }
            }
            Heading { text: "finish"; color: Theme.listeningInk; Layout.leftMargin: 11 }
            Flow {
                Layout.fillWidth: true
                spacing: 2
                Repeater {
                    model: Theme.finishes
                    ThemeChoice {
                        objectName: "finish-" + modelData
                        Accessible.name: modelData + " finish"
                        chosen: Theme.finish === modelData
                        onClicked: Theme.settings.finish = modelData
                    }
                }
            }
            Heading { text: "texture"; color: Theme.displayInk; Layout.leftMargin: 11 }
            RowLayout {
                Layout.fillWidth: true
                spacing: 2
                Repeater {
                    model: Theme.textures
                    ThemeChoice {
                        objectName: "texture-"+modelData
                        chosen: Theme.texture===modelData
                        onClicked: Theme.settings.texture=modelData
                    }
                }
                Item { Layout.fillWidth: true }
                ActionButton { text: "close"; onClicked: themes.close() }
            }
        }
        Attention {
            objectName: "themeFocus"
            emitting: false
            visible: !!subject
            motion: window.motion && themes.opened
            subject: themes.selection
            destination: subject ? subject.parent.y+subject.y+subject.height/2 : 0
            goal: Qt.point(subject ? subject.parent.x+subject.x+1 : 0, destination)
        }
    }
    Sheet {
        id: guide
        objectName: "guideSheet"
        readonly property real topEdge: header.parent.y + header.height + 4
        padding: 10
        x: window.width >= 840 ? header.parent.x+header.x+guideButton.x : 10
        width: Math.min(680, window.width-x-10)
        y: topEdge
        property bool projecting: false
        property real progress: projecting ? 1 : 0
        Behavior on progress {
            enabled: window.motion
            NumberAnimation { id: guideTurn; duration: 215; easing.type: Easing.InOutQuad }
        }
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside
        modal: projecting
        dim: true
        onAboutToShow: projecting=true
        onAboutToHide: projecting=false
        // Once the words have faded the empty popup must no longer catch
        // the next press on the guide button underneath.
        exit: Transition { PauseAnimation { duration: window.motion && guide.progress > 0 ? 155 : 0 } }
        height: Math.min(window.height-topEdge-4, guidance.implicitHeight+2*padding)
        onOpened: { page.contentY=0; page.forceActiveFocus(Qt.PopupFocusReason) }
        onClosed: guideButton.forceActiveFocus(Qt.PopupFocusReason)
        Overlay.modal: Item {}
        Overlay.modeless: Item {}
        // Project down the page with ink. The words and their hit areas
        // stay put while the map fades underneath.
        function inkAt(row) {
            const depth=Math.max(0,Math.min(1,(row.y-page.contentY)/page.height))
            return Math.max(0,Math.min(1,(progress-.18-.43*depth)/.39))
        }
        contentItem: ReadingPage {
            id: page
            objectName: "guidePage"
            contentHeight: guidance.implicitHeight
            Attention {
                // Keep the square in the viewport as the words scroll past.
                parent: page
                objectName: "guideFocus"
                emitting: false
                motion: false
                opacity: guide.progress
                readonly property real range: page.contentHeight-page.height
                visible: range>0
                readonly property real fraction: range>0 ? Math.max(0,Math.min(1,page.contentY/range)) : 0
                destination: halfSize+(height-2*halfSize)*fraction
                goal: Qt.point(width-halfSize,destination)
            }
            ColumnLayout {
                id: guidance
                width: parent.width-14
                spacing: 8
                component Line: ColumnLayout {
                    required property string subject
                    required property color ink
                    required property string detail
                    property alias detailName: body.objectName
                    opacity: guide.inkAt(this)
                    Layout.fillWidth: true
                    spacing: 2
                    Heading { text: parent.subject; color: parent.ink; Layout.topMargin: 0 }
                    Caption { id: body; Layout.fillWidth: true; color: Theme.text; text: parent.detail }
                }
                Line {
                    subject: "gestures"
                    ink: Theme.displayInk
                    detailName: "gestureCaption"
                    detail: "Drag with the right button for fine control. Double-click a map control to reset it. Esc or the other button cancels a drag."
                }
                Line {
                    subject: "effect order"; ink: Theme.widthInk
                    visible: soundmap.unifiedView
                    detail: "Widening can come before placement and reflections, after them, or blend both paths. Breadth and sides join next. Center sets the middle level. Band widths shape the sides before final width, pan, balance and bass focus. Match level is optional before the output ceiling."
                }
                Line {
                    subject: "sliders"; ink: Theme.displayInk
                    detail: "The searchlight shows sliders and presets. Drag a track or click a name for its meaning. " + (window.dragSpan ?
                        "Drag the name right or up to increase its value." :
                        "Choose calibrate drag in setup to set the travel for relative drags.")
                }
                Line {
                    subject: "triangle"; ink: Theme.placementInk
                    detail: field.spatial ? "Drag to move the source. Roll for height." +
                            (field.combined ? " Hover to reveal two squares for source spread." : "") :
                            "Drag or roll to pan."
                }
                Line {
                    subject: "crescent"; ink: Theme.listeningInk
                    detail: field.unified ? "Hold for mono. Drag the rear square for focus or the outer two for widening." :
                            !field.spatial ? "Hold to hear the shared center in mono. Release to return." : field.combined ? "Pull the rear square away for more focus. Pull the outer two apart for stereo width." :
                                             "Drag or roll for focus."
                }
                Line {
                    visible: field.combined
                    subject: field.unified ? "widening order" : "width order"; ink: Theme.widthInk
                    detail: "Drag between the marks. The triangle widens before 3D (0%), the crescent after (100%). Halfway blends both."
                }
                Line {
                    visible: field.unified
                    subject: "folds"; ink: Theme.roomInk
                    detail: "Pull an outer edge or pinch for final width. Lift the inner crease for breadth or the rear fold for placement."
                }
                Line {
                    subject: field.spatial ? "walls" : "wings"; ink: Theme.roomInk
                    detail: !field.spatial ? "Pull either tip or pinch for width. Each wing follows its channel. The lines separate as the channels differ. Roll for softness." : !field.six ? "Drag out for width and up for room. Roll for softness. Click two walls to choose a surface." :
                            "Drag out for "+(soundmap.microRoom ? "size" : "distance")+" or clockwise for louder reflections. Click to cycle materials or roll to blend."

                }
                Line {
                    visible: field.spatial
                    subject: "floor"; ink: Theme.roomInk
                    detail: "Drag to turn the view. Roll for height. Middle-click or press V to cycle views."
                }
                Line {
                    subject: "playback"; ink: Theme.inputInk
                    detail: "Hold mono or right-click to keep it. Saves stay stereo. Original and the match level setting both apply to saves."
                }
                Line { subject: "setup"; ink: Theme.displayInk; detail: "Click the source name for match level, audio and motion." }
                ActionButton { text: "close"; opacity: guide.inkAt(this); onClicked: guide.close() }
            }
        }
    }
    Sheet {
        id: calibration
        objectName: "dragCalibration"
        width: window.width
        height: window.height
        padding: 0
        property var samples: []
        onOpened: {
            samples = []
            sweep.forceActiveFocus(Qt.PopupFocusReason)
        }
        onClosed: calibrate.forceActiveFocus(Qt.PopupFocusReason)
        function record(distance) {
            // Ignore clicks and slips. Only a complete set changes the preference.
            if (distance < window.minimumStroke) return
            samples = samples.concat([distance])
            if (samples.length === 3) {
                preferences.dragSpan = Math.round(samples.slice().sort((a,b) => a-b)[1])
                preferences.sync()
                close()
            }
        }
        contentItem: Item {
            MouseArea {
                id: sweep
                objectName: "dragSample"
                anchors.fill: parent
                property point start
                property bool tracking: false
                onPressed: event => {
                    forceActiveFocus(Qt.MouseFocusReason)
                    start = Qt.point(event.x,event.y)
                    tracking = true
                }
                onCanceled: tracking = false
                onReleased: event => {
                    if (tracking && calibration.opened)
                        calibration.record(Math.hypot(event.x-start.x,event.y-start.y))
                    tracking = false
                }
                onActiveFocusChanged: if (!activeFocus) tracking = false
                Accessible.role: Accessible.Pane
                Accessible.name: instruction.text
            }
            Column {
                width: Math.min(parent.width-60, 410)
                anchors.centerIn: parent
                spacing: 10
                Heading {
                    text: "drag " + Math.min(3, calibration.samples.length+1) + " of 3"
                    color: sweep.tracking ? Theme.light : Theme.displayInk
                }
                Caption {
                    id: instruction
                    color: Theme.text
                    font.pixelSize: 16
                    width: parent.width
                    text: "Drag as far as feels natural for the full range of a relative drag. Release between drags. Any direction works."
                }
                Caption {
                    width: parent.width
                    text: "After three drags, sleight saves the middle distance."
                }
            }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 22
                ActionButton {
                    objectName: "resetDrag"
                    visible: window.dragSpan > 0
                    text: "restore default"
                    onClicked: {
                        preferences.dragSpan = 0
                        preferences.sync()
                        calibration.close()
                    }
                }
                ActionButton {
                    text: "cancel"
                    onClicked: calibration.close()
                }
            }
        }
    }
    Sheet {
        id: setup
        height: Math.min(window.height-28, setupColumn.implicitHeight+2*padding)
        objectName: "setupSheet"
        // Arriving from live input, land on the capture device. Focus scrolls it into view.
        onOpened: {
            soundmap.refreshReport()
            if (window.seekInput) { window.seekInput = false; deviceButton.forceActiveFocus(Qt.TabFocusReason) }
        }
        Flickable {
            anchors.fill: parent
            id: scrollSetup
            clip: true
            Connections {
                target: window
                function onActiveFocusItemChanged() {
                    const item=window.activeFocusItem
                    if (!setup.visible || !item || devices.visible || explanation.visible || calibration.visible) return
                    const y=item.mapToItem(setupColumn,0,0).y
                    if (y>=0 && y+item.height<=setupColumn.height)
                        scrollSetup.contentY=Math.max(0,Math.min(y,Math.max(scrollSetup.contentY,y+item.height-scrollSetup.height)))
                }
            }
            contentHeight: setupColumn.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ColumnLayout {
                id: setupColumn
                width: parent.width
                spacing: 2
                Heading { text: "sound"; color: Theme.placementInk; Layout.topMargin: 0 }
                Flow {
                    Layout.fillWidth: true
                    Layout.leftMargin: -11
                    spacing: 5
                    Repeater {
                        model: ["placement", "widening", "reflections"]
                        ActionButton {
                            required property string modelData
                            visible: field.combined || modelData==="reflections"
                            enabled: soundmap.unifiedView || modelData!=="reflections" || !field.combined || soundmap.placementOn
                            objectName: "stage-" + modelData
                            chosen: enabled && soundmap[modelData+"On"]
                            text: modelData + (chosen ? " on" : " off")
                            Accessible.checkable: true
                            Accessible.checked: chosen
                            onClicked: soundmap.setStage(modelData,!chosen)
                        }
                    }
                }
                Parameter {
                    Layout.fillWidth: true
                    label: "reflection level"
                    definition: "Adjusts the volume of the reflections in decibels. The direct sound stays at the same level."
                    subjectInk: Theme.roomInk
                    low: -25; high: 20; step: .1; notch: 1; unit: "dB"
                    amount: soundmap.reflectionDb
                    onEdited: n => soundmap.setReflectionDb(n)
                    localThumb: true
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: -11
                    ActionButton {
                        objectName: "matchLevel"
                        text: chosen ? "match level on" : "match level off"
                        chosen: soundmap.matchedLevel
                        Accessible.checkable: true
                        Accessible.checked: chosen
                        Accessible.description: matchPurpose.text
                        onClicked: soundmap.match()
                    }
                    Caption {
                        id: matchPurpose
                        Layout.fillWidth: true
                        text: "Turn down whichever is louder, the original or the mix. Saves use this level too."
                    }
                }
                Heading { text: "room"; color: Theme.roomInk; visible: field.six && !field.separate }
                RowLayout {
                    visible: field.combined && field.six && !field.separate
                    Caption { text: "model"; rightPadding: 6 }
                    ActionButton {
                        text: "MICRO"
                        objectName: "microTiming"
                        chosen: soundmap.microRoom
                        onClicked: soundmap.useMicroRoom()
                    }
                    ActionButton {
                        text: "distance"
                        objectName: "distanceTiming"
                        chosen: !soundmap.microRoom && !soundmap.scaledRoom
                        onClicked: soundmap.setStage("scaled_room", false)
                    }
                    ActionButton {
                        text: "scaled"
                        objectName: "scaledTiming"
                        chosen: soundmap.scaledRoom
                        onClicked: soundmap.setStage("scaled_room", true)
                    }
                }
                Parameter {
                    id: roomSize
                    visible: field.six && !field.separate
                    Layout.fillWidth: true
                    label: soundmap.microRoom ? "size" : "room size"
                    definition: soundmap.microRoom ? "Scales the room and source distance together." :
                                "Sets the distance between opposite surfaces. Each surface is half that distance from the listener."
                    subjectInk: Theme.roomInk
                    low: 2; high: 2*soundmap.maxWallDistance; step: .01; notch: .1; unit: "m"
                    amount: 2*field.wallDistance
                    onEdited: n => soundmap.editWall(field.face,n/2,field.material)
                    localThumb: true
                }
                Heading { text: "listening"; color: Theme.listeningInk; visible: field.spatial }
                Flow {
                    objectName: "heads"
                    visible: field.spatial
                    Layout.fillWidth: true
                    Layout.bottomMargin: 8
                    spacing: 2
                    Caption { text: "head"; height: 36; rightPadding: 8; verticalAlignment: Text.AlignVCenter }
                    Repeater {
                        model: soundmap.heads
                        ActionButton {
                            required property var modelData
                            text: modelData.label
                            objectName: "head-" + modelData.id
                            Accessible.name: modelData.detail
                            ToolTip.visible: hovered || visualFocus
                            ToolTip.text: modelData.detail
                            ToolTip.delay: 600
                            chosen: soundmap.head === modelData.id
                            onClicked: soundmap.setHead(modelData.id)
                        }
                    }
                }
                ActionButton {
                    visible: field.spatial && !soundmap.unifiedView
                    Layout.leftMargin: -11
                    objectName: "classic"
                    text: "classic 3D"
                    chosen: soundmap.classic
                    onClicked: soundmap.useClassic(!soundmap.classic)
                }
                Heading { text: "motion"; color: Theme.displayInk }
                RowLayout {
                    Layout.leftMargin: -11
                    ActionButton {
                        text: "reduce motion"
                        chosen: window.reduced
                        onClicked: preferences.reduced = !preferences.reduced
                    }
                    ActionButton {
                        id: calibrate
                        objectName: "calibrateDrag"
                        text: "calibrate drag"
                        onClicked: calibration.open()
                    }
                    Caption {
                        visible: window.dragSpan > 0
                        text: Math.round(window.dragSpan) + " px"
                        font.family: Theme.mono.name
                    }
                }
                Heading { text: "input"; color: Theme.inputInk; visible: soundmap.routesPlayer || soundmap.captureAllowed || soundmap.filterAvailable }
                RowLayout {
                    visible: soundmap.filterAvailable
                    enabled: !soundmap.liveOn
                    Caption { text: "PipeWire" }
                    ActionButton {
                        objectName: "bufferedTransport"
                        text: "buffered"
                        chosen: !soundmap.nativeFilter
                        onClicked: soundmap.setNativeFilter(false)
                    }
                    ActionButton {
                        objectName: "nativeTransport"
                        text: "native"
                        chosen: soundmap.nativeFilter
                        onClicked: soundmap.setNativeFilter(true)
                    }
                }
                RowLayout {
                    objectName: "playerRow"
                    visible: soundmap.routesPlayer
                    Caption { text: "PipeWire player"; Layout.fillWidth: true }
                    TextField {
                        background: null
                        color: activeFocus ? Theme.accent : Theme.text
                        Layout.maximumWidth: 240
                        font.family: Theme.sans.name
                        font.pixelSize: 15
                        text: soundmap.playerName
                        Accessible.name: "Exact player name or executable"
                        onEditingFinished: soundmap.setPlayer(text)
                    }
                }
                RowLayout {
                    visible: soundmap.captureAllowed
                    Caption { text: "live input"; Layout.fillWidth: true }
                    ActionButton {
                        id: deviceButton
                        objectName: "chooseInput"
                        Layout.maximumWidth: 290
                        ToolTip.visible: (hovered || visualFocus) && contentItem.truncated
                        ToolTip.text: text
                        text: devices.selected || "choose a stereo capture device"
                        onClicked: devices.open()
                    }
                    ActionButton {
                        text: "connect"
                        enabled: devices.selected.length > 0 && !soundmap.liveOn && !soundmap.working
                        onClicked: { soundmap.liveInput(devices.selected); setup.close() }
                    }
                }
                Caption {
                    visible: soundmap.captureAllowed
                    Layout.fillWidth: true
                    text: "For live input use a separate stereo capture device at 44.1 kHz, such as an interface or a virtual cable carrying your player. Playback follows the system output at connection."
                }
                RowLayout {
                    visible: soundmap.liveReport !== ""
                    Heading { text: "report"; color: Theme.widthInk; Layout.fillWidth: true }
                    ActionButton {
                        objectName: "setupReport"
                        text: "copy report"
                        onClicked: soundmap.copyReport()
                    }
                }
                Caption {
                    objectName: "setupReportText"
                    visible: soundmap.liveReport !== ""
                    Layout.fillWidth: true
                    text: soundmap.liveReport
                    font.family: Theme.mono.name
                    color: Theme.quiet
                }
                ActionButton { Layout.leftMargin: -11; text: "close"; onClicked: setup.close() }
            }
        }
    }
    Sheet {
        id: devices
        property string selected: ""
        height: Math.min(420,window.height-40)
        onOpened: choices.openList(selected)
        onClosed: deviceButton.forceActiveFocus()
        ColumnLayout {
            anchors.fill: parent
            Heading { text: "input"; color: Theme.inputInk; Layout.leftMargin: 34 }
            DeviceList {
                id: choices
                Layout.fillWidth: true
                Layout.fillHeight: true
                motion: window.motion && devices.visible
                onPicked: name => { devices.selected=name; devices.close() }
            }
            ActionButton { text: "close"; onClicked: devices.close() }
        }
    }
    Sheet {
        id: failure
        objectName: "problemSheet"
        height: Math.min(window.height-24, problemColumn.implicitHeight+2*padding)
        onOpened: problemPage.contentY=0
        onClosed: soundmap.dismiss()
        // A problem found at start, before this sheet existed, still shows.
        Component.onCompleted: Qt.callLater(() => { if (soundmap.problem) failure.open() })
        Connections {
            target: soundmap
            function onChanged() {
                if (soundmap.problem && !failure.visible) failure.open()
                // A notice the session settled by itself goes away with it.
                else if (!soundmap.problem && failure.visible) failure.close()
            }
        }
        ColumnLayout {
            id: problemColumn
            anchors.fill: parent
            Caption {
                Layout.fillWidth: true
                text: soundmap.problem.split("\n")[0]
                font.bold: true
                color: "#ffb49a"
            }
            ReadingPage {
                id: problemPage
                ScrollIndicator.vertical: ScrollIndicator {}
                objectName: "problemPage"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredHeight: contentHeight
                activeFocusOnTab: contentHeight > height
                contentHeight: problemBody.implicitHeight
                ColumnLayout {
                    id: problemBody
                    width: parent.width
                    Caption {
                        Layout.fillWidth: true
                        text: soundmap.problem.split("\n").slice(2,-2).join("\n")
                        Accessible.role: Accessible.AlertMessage
                        Accessible.name: soundmap.problem
                    }
                    // What copy report puts on the clipboard, shown before it is copied.
                    Caption {
                        objectName: "problemReportText"
                        visible: reportButton.visible
                        Layout.fillWidth: true
                        text: soundmap.liveReport
                        font.family: Theme.mono.name
                        color: Theme.quiet
                    }
                }
            }
            RowLayout {
                ActionButton {
                    objectName: "remedy"
                    text: soundmap.remedy
                    // Some remedies happen outside sleight and have no button.
                    visible: text !== ""
                    onClicked: {
                        const action=text
                        failure.close()
                        switch (action) {
                        case "setup": setup.open(); break
                        case "presets":
                            if (!controlsButton.checked) controlsButton.click()
                            presets.open()
                            break
                        case "choose preset": loadPreset.open(); break
                        case "save elsewhere": savePreset.open(); break
                        case "save audio": saveAudio.open(); break
                        case "choose folder": recordFolder.choose(); break
                        case "show folder": Qt.openUrlExternally(soundmap.savedFolder); break
                        case "play again": soundmap.play(); break
                        case "live": soundmap.live(); break
                        case "from start": soundmap.setPassage(0,soundmap.wholeSong ? 0 : soundmap.length); break
                        case "live": soundmap.live(); break
                        case "live input": window.seekInput = true; setup.open(); break
                        default: song.open()
                        }
                    }
                }
                ActionButton {
                    id: reportButton
                    objectName: "problemReport"
                    // Review the report before sharing it.
                    visible: soundmap.liveReport !== "" && soundmap.reportOffered
                    text: "copy report"
                    onClicked: soundmap.copyReport()
                }
                ActionButton { text: "close"; onClicked: failure.close() }
            }
            Caption { Layout.fillWidth: true; text: soundmap.problem.split("\n").pop(); font.family: Theme.mono.name }
        }
    }
    Sheet {
        id: sources
        objectName: "source"
        // Playback updates must not rebuild the menu under the pointer.
        readonly property string liveAction: soundmap.liveOn ? "" : soundmap.exampleAvailable ? "live example" : soundmap.supportsLive ? "live" :
                                             soundmap.captureAllowed ? "live input" : ""
        readonly property var actions: liveAction ? ["open a song",liveAction,"setup"] : ["open a song","setup"]
        width: 170
        height: sourceRows.implicitHeight + 2*padding
        padding: 8
        readonly property real originX: header.parent.x + header.x + sourceButton.x + 20
        readonly property real originY: header.parent.y + header.y + header.height + 16
        x: originX - padding
        y: originY - padding
        Overlay.modal: Item {}
        onOpened: sourceChoices.itemAt(0).forceActiveFocus(Qt.PopupFocusReason)
        onClosed: sourceButton.forceActiveFocus(Qt.PopupFocusReason)

        Column {
            id: sourceRows
            width: parent.width
            Repeater {
                id: sourceChoices
                model: sources.actions
                delegate: ActionButton {
                    required property int index
                    width: sourceRows.width
                    required property string modelData
                    text: modelData
                    objectName: modelData==="setup" ? "openSetup" : ""
                    enabled: modelData==="open a song" || modelData==="setup" || !soundmap.working
                    rightPadding: 24
                    size: 17
                    chosen: activeFocus
                    highlighted: activeFocus
                    Component.onCompleted: contentItem.horizontalAlignment = Text.AlignLeft
                    onHoveredChanged: if (hovered && enabled) forceActiveFocus(Qt.MouseFocusReason)
                    function move(reason) {
                        const step=reason===Qt.TabFocusReason ? 1 : -1
                        for (let i=1; i<sourceChoices.count; i++) {
                            const next=sourceChoices.itemAt((index+i*step+sourceChoices.count)%sourceChoices.count)
                            if (next.enabled) { next.forceActiveFocus(reason); break }
                        }
                    }
                    Keys.onUpPressed: move(Qt.BacktabFocusReason)
                    Keys.onDownPressed: move(Qt.TabFocusReason)
                    Keys.onReturnPressed: click()
                    Keys.onEnterPressed: click()
                    onClicked: {
                        const action=modelData
                        sources.close()
                        if (action==="open a song") song.open()
                        else if (action==="live example") soundmap.liveExample()
                        else if (action==="live") soundmap.live()
                        else { window.seekInput = action==="live input"; setup.open() }
                    }
                }
            }
        }
    }
    readonly property bool sheetFocus: presets.visible || guide.visible || themes.visible ||
                                       setup.visible || explanation.visible || devices.visible
    // The triangle stays on the sliders button. Only the ray and receiver travel.
    component Ray: Shape {
        id: ray
        required property color ink
        required property point receiver
        transformOrigin: Item.TopLeft
        rotation: Math.atan2(receiver.y-y,receiver.x-x)*180/Math.PI-45
        ShapePath {
            strokeColor: "transparent"
            fillColor: ray.ink
            PathSvg { path: "M5 5 l17 8 h-9 v9 Z" }
        }
    }
    Attention {
        id: searchlight
        objectName: "searchlight"
        motion: window.motion && !presets.visible && !(row && (row.dragging || field.adjusting !== ""))
        opacity: (presets.visible ? 1 : header.opacity) * window.backgroundInk
        readonly property real inFlight: window.ease(Math.hypot(goal.x-focusX, goal.y-focusY)/36)
        readonly property real deployed: window.ease(controlsButton.progress)
        emphasis: controlsButton.emphasis
        sliderThumb: true
        pressure: row ? row.thumbPressure : 0
        Amplification on pressure { enabled: window.motion }
        sourceX: header.parent.x + header.x + controlsButton.x + controlsButton.width/2 - 8
        // Common thread's 36-unit searchlight, relative to the source pivot.
        // The ray starts at (5,5) and its wings meet the square's far edges.
        sourceY: header.parent.y + header.y + controlsButton.y + controlsButton.height/2 - 8
        sourceInk: Theme.mix(controlsButton.visualFocus ? Theme.accent : controlsButton.tint,Theme.page,.68*window.presetDepth)
        readonly property real homeX: sourceX + 19
        readonly property real homeY: sourceY + 19
        readonly property real buttonLeft: stage.parent.x+stage.x+presetButton.x
        readonly property real buttonMiddle: presets.bottom+presetButton.height/2
        readonly property point buttonRay: Qt.point(buttonLeft-12,buttonMiddle)
        readonly property point buttonSquare: Qt.point(buttonLeft+presetButton.width-3,buttonMiddle)
        readonly property Item row: controls.enabled && !guide.visible && !sources.visible &&
                                    !presets.visible && !presetButton.pointed && !themes.visible ? controls.focusedRow : null
        destination: homeY
        subject: row
        goal: presets.visible || presetButton.pointed ? buttonSquare :
              row ? Qt.point(stage.parent.x + stage.x + controls.x + row.x + row.thumbX,
                             stage.parent.y + stage.y + controls.y + row.y + row.thumbY)
                  : Qt.point(homeX, homeY)
        readonly property real travel: Math.min(1,Math.hypot(focusX-homeX,focusY-homeY)/24)
        focusInk: window.sheetFocus || saveButton.receiving ? "transparent" :
                  Theme.mix(sourceInk, Theme.accent, Math.max(deployed, travel))
        property point origin: presets.visible || presetButton.pointed ? buttonRay : row ?
            Qt.point(stage.parent.x+stage.x+controls.x+row.x-(stage.stacked ? 9 : 12),
                     stage.parent.y+stage.y+controls.y+row.y+row.nameButton.height/2) : Qt.point(sourceX,sourceY)
        Behavior on origin {
            enabled: searchlight.motion
            FocusGlide { id: rayTravel; duration: searchlight.duration }
        }
        onMotionChanged: if (!motion) rayTravel.complete()
        Ray {
            visible: !presets.visible && !searchlight.row && !presetButton.pointed
            opacity: 1-searchlight.deployed
            x: searchlight.sourceX
            y: searchlight.sourceY
            receiver: searchlight.position
            ink: searchlight.focusInk
        }
        Shape {
            id: cue
            objectName: "sliderCue"
            // Close the chevron's notch onto the broad edge of the source.
            // Its pivot stays beside the button as the square crosses columns.
            visible: presets.visible || searchlight.row || presetButton.pointed
            x: searchlight.origin.x
            y: searchlight.origin.y
            readonly property real t: window.presetDepth
            readonly property real dx: presets.x+presets.padding+selection.targetX-x
            readonly property real dy: presets.y+presets.padding+selection.targetY-y
            transformOrigin: Item.TopLeft
            rotation: t*Math.atan2(-dy,-dx)*180/Math.PI
            // Two wings share a horizontal base from notch to tip. Each
            // carries one focus square of ink, growing to 1½ as the notch closes.
            readonly property real back: -6 + .23*t
            readonly property real tip: 7 + 1.82*t
            readonly property real notch: back + 4*(1-t)
            readonly property real rise: (2+t)*(2*searchlight.halfSize)**2/(tip-notch)
            ShapePath {
                strokeColor: "transparent"
                fillColor: Theme.accent
                startX: cue.back; startY: -cue.rise
                PathLine { x: cue.tip; y: 0 }
                PathLine { x: cue.back; y: cue.rise }
                PathLine { x: cue.notch; y: 0 }
                PathLine { x: cue.back; y: -cue.rise }
            }
        }
    }
    Sheet {
        id: presets
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnReleaseOutside
        property bool projecting: false
        onAboutToShow: projecting=true
        onAboutToHide: {
            selection.hold()
            projecting=false
            presetButton.forceActiveFocus(Qt.PopupFocusReason)
        }
        modal: projecting
        Overlay.modeless: Item {}
        // Keep the returning square painted, release the input grab now.
        enabled: projecting
        exit: Transition { PauseAnimation { duration: window.motion && window.presetDepth > 0 ? 190 : 0 } }
        function strength(depth) {
            return Math.min(1,Math.max(0,(window.presetDepth-.18-.46*depth)/.36))
        }
        objectName: "presetsSheet"
        // Wide enough that a named row keeps its name beside rename and remove.
        width: Math.min(window.width-24, 626)
        x: window.width-width-12
        readonly property real bottom: stage.parent.y+stage.y+presetButton.y
        y: bottom-height
        padding: 12
        readonly property real cueHeight: 34
        height: Math.max(actions.implicitHeight, library.implicitHeight)+2*padding+cueHeight
        Overlay.modal: Item {}
        onOpened: {
            (soundmap.working ? recallRow.first() : pinRow.first()).forceActiveFocus(Qt.PopupFocusReason)
            selection.follow(selection.motion)
        }
        onClosed: {
            keepField.clear()
            keepRow.reset()
        }
        // Everything but the named list keeps its place. The list gets the
        // rest of the window and leaves half a row showing when more follow.
        readonly property real gap: bottom<458 ? 6 : 16
        readonly property int rowHeight: bottom<458 ? 32 : 36
        readonly property real fixed: 3*rowHeight + 2*gap + comparisons.height
        readonly property real room: bottom - 42 - 2*padding - fixed - cueHeight
        function reveal(item) {
            if (!item || !item.named) return
            const row=item.parent
            namedScroll.contentY=Math.max(0,Math.min(row.y,Math.max(namedScroll.contentY,row.y+row.height-namedScroll.height)))
        }
        function step(item, forward) {
            const next=item.nextItemInFocusChain(forward)
            next.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason)
        }
        function focusNamed(name) {
            const index=soundmap.namedPresets.indexOf(name)
            const target=index<0 ? keepField : namedRows.itemAt(index).command
            target.forceActiveFocus(Qt.TabFocusReason)
        }

        component Command: ActionButton {
            property real offset: 0
            property bool named: false
            property real markerX: parent===library ? actions.width+4 : 20
            readonly property real center: offset+y+height/2
            width: parent.width
            height: presets.rowHeight
            leftPadding: parent===library ? 18 : 40
            rightPadding: 30
            size: 17
            opacity: presets.strength(1-Math.min(1,center/Math.max(1,selection.height)))
            ink: selection.inkAt(center,height)
            highlighted: activeFocus
            Component.onCompleted: contentItem.horizontalAlignment=Text.AlignLeft
            onHoveredChanged: if (hovered && enabled && !keepField.activeFocus) forceActiveFocus(Qt.MouseFocusReason)
            onActiveFocusChanged: if (activeFocus) { presets.current=this; presets.reveal(this) }
            Keys.onDownPressed: presets.step(this, true)
            Keys.onUpPressed: presets.step(this, false)
            Keys.onReturnPressed: click()
            Keys.onEnterPressed: click()
        }
        // A quiet word beside a named row, for the pointer. F2 and Delete
        // do the same from the keyboard.
        component Word: ActionButton {
            id: word
            size: 14
            focusPolicy: Qt.NoFocus
            padding: 3
            implicitWidth: Math.ceil(wordMetrics.advanceWidth) + 16
            TextMetrics { id: wordMetrics; text: word.text; font.family: word.face; font.pixelSize: word.size; font.weight: Font.ExtraBold; font.letterSpacing: .138 }
        }
        // A name typed in place. Esc leaves the sheet open and the name as it was.
        component NameField: TextField {
            signal cancel()
            background: null
            padding: 0
            leftPadding: 0
            font.family: Theme.serif.name
            font.pixelSize: 17
            color: Theme.accent
            selectionColor: Theme.selected
            selectedTextColor: Theme.page
            placeholderText: "name"
            placeholderTextColor: Theme.quiet
            selectByMouse: true
            maximumLength: 80
            Keys.onEscapePressed: event => { event.accepted=true; cancel() }
            // A held Enter must not both arm and confirm a replacement.
            Keys.onReturnPressed: event => { event.accepted=event.isAutoRepeat }
            Keys.onEnterPressed: event => { event.accepted=event.isAutoRepeat }

        }
        // A kept preset. Press to recall it. edit (F2) opens its name for
        // retyping and offers remove; Delete removes. Both remove on a second press.
        component NamedRow: Item {
            id: row
            required property string modelData
            required property int index
            readonly property Item command: name
            width: namedColumn.width
            height: name.height
            property bool editing: false
            property bool removing: false
            property string armed: ""
            readonly property bool pointed: name.hovered || word.hovered
            readonly property bool active: name.activeFocus || field.activeFocus || pointed
            onActiveChanged: if (!active) { removing=false; editing=false; armed="" }
            function edit() {
                field.text=modelData
                armed=""
                editing=true
                field.forceActiveFocus()
                field.selectAll()
            }
            function commit() {
                const next=field.text.trim()
                // An empty name is refused without a word; the field stays open.
                if (!next) return
                if (next===modelData) { editing=false; name.forceActiveFocus(); return }
                // Another preset of this name is replaced on the second Enter.
                if (soundmap.namedPresets.indexOf(next)>=0 && armed!==next) { armed=next; return }
                // Renaming rebuilds the rows, this one too. Hold on to the sheet first.
                const sheet=presets
                soundmap.renameNamed(modelData, next)
                Qt.callLater(sheet.focusNamed, next)
            }
            function remove() {
                if (!removing) { removing=true; return }
                const after=soundmap.namedPresets[index+1] || soundmap.namedPresets[index-1] || ""
                const sheet=presets
                soundmap.removeNamed(modelData)
                Qt.callLater(sheet.focusNamed, after)
            }
            Command {
                id: name
                objectName: "named-" + row.modelData
                face: row.editing ? Theme.sans.name : Theme.serif.name
                named: true
                offset: namedScroll.y - namedScroll.contentY + row.y
                width: row.width
                text: row.editing ? (row.armed && row.armed===field.text.trim() ? "replace" : "") : row.modelData
                rightPadding: row.active ? word.width + 34 : 30
                Accessible.name: row.modelData
                Accessible.description: "recall · F2 edits the name · Delete removes"
                onClicked: { presets.close(); soundmap.recallNamed(row.modelData) }
                // A held key repeats. Only a fresh press arms, confirms or opens.
                Keys.onPressed: event => {
                    if (event.key!==Qt.Key_F2 && event.key!==Qt.Key_Delete) return
                    event.accepted=true
                    if (event.isAutoRepeat) return
                    if (event.key===Qt.Key_F2) row.edit()
                    else row.remove()
                }
            }
            Word {
                id: word
                objectName: row.editing || row.removing ? "remove" : "edit"
                visible: row.active
                anchors.right: parent.right
                anchors.rightMargin: 26
                anchors.verticalCenter: parent.verticalCenter
                text: row.removing ? "confirm" : row.editing ? "remove" : "edit"
                chosen: row.removing
                onClicked: row.editing || row.removing ? row.remove() : row.edit()
            }
            NameField {
                id: field
                objectName: "renameField"
                visible: row.editing
                x: name.leftPadding + (name.text ? 76 : 0)
                width: row.width - x - word.width - 34
                anchors.verticalCenter: parent.verticalCenter
                onAccepted: row.commit()
                Keys.onUpPressed: event => event.accepted=true
                Keys.onDownPressed: event => event.accepted=true
                onTextChanged: row.removing=false
                Keys.onDeletePressed: event => { event.accepted=!text; if (!text && !event.isAutoRepeat) row.remove() }
                onCancel: { row.editing=false; row.armed=""; row.removing=false; name.forceActiveFocus() }
            }
        }
        property Item current: null
        // Rows are rebuilt when a name changes. Hold the aim until the next one takes focus.
        property real currentCenter: 0
        Binding {
            target: presets
            property: "currentCenter"
            value: presets.current ? presets.current.center : 0
            when: presets.current !== null
            restoreMode: Binding.RestoreNone
        }
        component SlotRow: Item {
            id: slots
            required property string label
            required property bool pinning
            function first() { return choices.itemAt(0) }
            width: actions.width
            height: presets.rowHeight
            Heading {
                x: 40
                anchors.verticalCenter: parent.verticalCenter
                text: slots.label
                color: Theme.placementInk
            }
            Repeater {
                id: choices
                model: 2
                Command {
                    required property int index
                    offset: slots.y
                    width: (slots.width-128)/2
                    x: 104 + index*width
                    leftPadding: 16
                    rightPadding: 16
                    markerX: x+3
                    text: String(index+1)
                    Accessible.name: slots.label+" "+text
                    objectName: slots.label+"-"+text
                    enabled: !slots.pinning || !soundmap.working
                    onClicked: {
                        presets.close()
                        if (slots.pinning) soundmap.pin(index+1)
                        else soundmap.recall(index+1)
                    }
                }
            }
        }
        Column {
            id: actions
            opacity: presets.strength(.84)
            width: parent.width-library.width
            Item {
                id: comparisons
                visible: soundmap.unifiedView
                width: parent.width
                height: visible ? 2*presets.rowHeight+presets.gap : 0
                Heading {
                    x: 40
                    height: presets.rowHeight
                    verticalAlignment: Text.AlignVCenter
                    text: "compare"
                    color: Theme.listeningInk
                }
                Command {
                    objectName: "compare-return"
                    visible: soundmap.comparisonActive
                    offset: comparisons.y
                    x: 139
                    width: parent.width-x
                    markerX: x+3
                    leftPadding: 16
                    rightPadding: 4
                    text: "return to mix"
                    onClicked: { presets.close(); soundmap.compareScene(-1) }
                }
                // Keep all three targets still while auditioning. Only an
                // explicit return or dismissal leaves this row.
                Row {
                    id: starts
                    x: 24
                    y: presets.rowHeight
                    Repeater {
                        model: ["stereo", "3D", "3D + breadth"]
                        Command {
                            required property int index
                            required property string modelData
                            objectName: "compare-"+["stereo", "3d", "breadth"][index]
                            text: modelData
                            width: implicitWidth+6
                            leftPadding: 16
                            rightPadding: 6
                            offset: comparisons.y+starts.y
                            markerX: starts.x+x+3
                            chosen: soundmap.comparisonIndex===index
                            onClicked: soundmap.compareScene(index)
                        }
                    }
                }
            }
            SlotRow { id: pinRow; label: "pin"; pinning: true }
            SlotRow { id: recallRow; label: "recall"; pinning: false }
            Item { width: 1; height: presets.gap }
            Item {
                id: keepRow
                width: actions.width
                height: presets.rowHeight
                property bool armed: false
                property bool saved: false
                function reset() { armed=false; saved=false }
                function commit() {
                    const name=keepField.text.trim()
                    if (!name || saved || soundmap.working) return
                    if (!armed && soundmap.namedPresets.indexOf(name)>=0) { armed=true; return }
                    armed=false
                    if (soundmap.keep(name)) {
                        keepField.clear()
                        saved=true
                        mark.confirm()
                        Qt.callLater(presets.focusNamed, name)
                    }
                }
                NameField {
                    id: keepField
                    objectName: "pinAsField"
                    readonly property real center: keepRow.y+keepRow.height/2
                    readonly property bool named: false
                    enabled: !soundmap.working
                    placeholderText: "preset name"
                    Accessible.name: placeholderText
                    x: 40
                    width: saveNamed.x-x-10
                    height: parent.height
                    onActiveFocusChanged: if (activeFocus) { presets.current=this; keepRow.reset() } else keepRow.armed=false
                    onTextChanged: keepRow.reset()
                    onAccepted: keepRow.commit()
                    onCancel: { clear(); presets.step(this,false) }
                    Keys.onUpPressed: presets.step(this,false)
                    Keys.onDownPressed: presets.step(this,true)
                }
                ActionButton {
                    id: saveNamed
                    objectName: "saveNamed"
                    focusPolicy: Qt.NoFocus
                    anchors.right: parent.right
                    anchors.rightMargin: 24
                    height: parent.height
                    rightPadding: 32
                    width: keepRow.armed ? implicitWidth+24 : 40
                    enabled: keepField.enabled && !!keepField.text.trim() && !keepRow.saved
                    text: keepRow.armed ? "replace" : ""
                    Accessible.name: keepRow.saved ? "preset saved" : keepRow.armed ? "replace preset" : "save preset"
                    onClicked: keepRow.commit()
                    SaveMark {
                        id: mark
                        objectName: "presetSaveMark"
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        width: 24; height: 24
                        audio: false
                        filled: selection.naming
                        pending: saveNamed.enabled
                        saved: keepRow.saved
                        ink: saved || pending ? Theme.accent : Theme.quiet
                        motion: window.motion && presets.visible
                    }
                }
            }
            Item { width: 1; height: presets.gap }
            Flickable {
                id: namedScroll
                objectName: "namedPresets"
                width: parent.width
                readonly property real rowHeight: presets.rowHeight
                height: contentHeight <= presets.room ? contentHeight
                        : Math.max(1.5*rowHeight, (Math.floor((presets.room-rowHeight/2)/rowHeight)+.5)*rowHeight)
                contentHeight: namedColumn.height
                clip: true
                interactive: contentHeight > height
                boundsBehavior: Flickable.StopAtBounds
                Column {
                    id: namedColumn
                    width: namedScroll.width
                    Repeater {
                        id: namedRows
                        model: soundmap.namedPresets
                        onModelChanged: keepRow.reset()
                        NamedRow {}
                    }
                }
            }
        }
        Column {
            id: library
            opacity: presets.strength(.12)
            anchors.right: parent.right
            width: Math.round(parent.width*.39)
            property bool artists: false
            property int effectIndex: 0
            property int artistIndex: 0
            readonly property int index: artists ? artistIndex : effectIndex
            readonly property int lines: Math.max(3,Math.min(10,
                Math.floor((presets.bottom-42-2*presets.padding-presets.gap-presets.cueHeight)/presets.rowHeight)-3))
            function point(i) {
                catalog.cancelFlick()
                const row=entries.itemAt(Math.max(0,Math.min(entries.count-1,i)))
                if (!row) return
                row.forceActiveFocus(Qt.OtherFocusReason)
                reveal(row)
            }
            function reveal(row) {
                if (artists) artistIndex=row.index
                else effectIndex=row.index
                const top=row.index*presets.rowHeight
                catalog.contentY=Math.max(0,Math.min(top,Math.max(catalog.contentY,
                    top+presets.rowHeight-catalog.height)))
            }
            function choose(next) {
                artists=next
                point(index)
            }
            Row {
                id: categories
                width: parent.width
                Repeater {
                    model: ["effects","artists"]
                    Command {
                        required property int index
                        required property string modelData
                        objectName: "browse-"+modelData
                        width: categories.width/2
                        leftPadding: 18
                        rightPadding: 1
                        markerX: actions.width+x+5
                        text: modelData
                        chosen: library.artists===(index===1)
                        ink: Theme.widthInk
                        onClicked: library.choose(index===1)
                        Keys.onLeftPressed: library.choose(false)
                        Keys.onRightPressed: library.choose(true)
                        Keys.onDownPressed: library.choose(index===1)
                    }
                }
            }
            Flickable {
                id: catalog
                objectName: "presetCatalog"
                width: parent.width
                height: library.lines*presets.rowHeight
                contentHeight: records.height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.VerticalFlick
                onHeightChanged: if (presets.current && presets.current.parent===records)
                    library.reveal(presets.current)
                // Track movement in viewport coordinates. A row sliding
                // under a stationary mouse must not steal keyboard focus.
                MouseArea {
                    parent: catalog
                    anchors.fill: parent
                    acceptedButtons: Qt.NoButton
                    hoverEnabled: true
                    onPositionChanged: mouse => {
                        if (catalog.moving || skim.pressed || keepField.activeFocus) return
                        const row=entries.itemAt(Math.floor((catalog.contentY+mouse.y)/presets.rowHeight))
                        if (row) row.forceActiveFocus(Qt.MouseFocusReason)
                    }
                    property real steps: 0
                    onWheel: event => {
                        event.accepted=true
                        const delta=event.pixelDelta.y ? event.pixelDelta.y/presets.rowHeight
                                                       : event.angleDelta.y/120
                        if (delta*steps<0) steps=0
                        steps+=delta
                        const rows=Math.trunc(steps)
                        if (!rows) return
                        steps-=rows
                        library.point(library.index-rows)
                    }
                }
                // Follow the row crossing the square during a flick. Scrolling
                // only moves attention. Activation is always explicit.
                onMovementStarted: {
                    anchorRow=presets.current && presets.current.parent===records ?
                        Math.round(library.index-contentY/presets.rowHeight) : 0
                }
                property int anchorRow: 0
                onContentYChanged: if (moving) {
                    const i=Math.round(contentY/presets.rowHeight)+anchorRow
                    const row=entries.itemAt(Math.min(entries.count-1,Math.max(0,i)))
                    if (row) row.forceActiveFocus(Qt.OtherFocusReason)
                }
                onMovementEnded: if (presets.current && presets.current.parent===records)
                    library.reveal(presets.current)
                // Drag the square to skim the whole list without applying
                // a mix. Each end of the gutter reaches the matching end.
                MouseArea {
                    id: skim
                    parent: catalog
                    objectName: "presetSkim"
                    width: 16
                    height: catalog.height
                    preventStealing: true
                    property real startY
                    property int startIndex
                    onPressed: mouse => {
                        library.point(Math.floor((catalog.contentY+mouse.y)/presets.rowHeight))
                        startIndex=library.index
                        startY=mouse.y
                    }
                    onPositionChanged: mouse => {
                        if (!pressed) return
                        const dy=mouse.y-startY
                        const rate=dy<0 ? startIndex/Math.max(1,startY)
                            : (entries.count-1-startIndex)/Math.max(1,height-startY)
                        const i=Math.max(0,Math.min(entries.count-1,Math.round(startIndex+dy*rate)))
                        const line=Math.max(0,Math.min(library.lines-1,Math.floor(mouse.y/presets.rowHeight)))
                        catalog.contentY=Math.max(0,Math.min(catalog.contentHeight-height,
                            (i-line)*presets.rowHeight))
                        library.point(i)
                    }
                }
                Column {
                    id: records
                    width: catalog.width
                    Repeater {
                        id: entries
                        model: library.artists ? soundmap.artistPresets : soundmap.effectPresets
                        Command {
                            required property string modelData
                            required property int index
                            objectName: (library.artists ? "artist-" : "effect-")+modelData
                            text: modelData
                            hoverEnabled: false
                            Accessible.description: soundmap.presetCue(modelData)
                            offset: catalog.y-catalog.contentY
                            markerX: actions.width+5
                            leftPadding: 18
                            rightPadding: 2
                            Component.onCompleted: {
                                contentItem.horizontalAlignment=Text.AlignLeft
                                contentItem.minimumPixelSize=12
                                contentItem.fontSizeMode=Text.HorizontalFit
                            }
                            onActiveFocusChanged: if (activeFocus && !catalog.moving) library.reveal(this)
                            Keys.onLeftPressed: library.choose(false)
                            Keys.onRightPressed: library.choose(true)
                            Keys.onPressed: event => {
                                if (event.key===Qt.Key_Home) library.point(0)
                                else if (event.key===Qt.Key_End) library.point(entries.count-1)
                                else if (event.key===Qt.Key_PageDown) library.point(index+library.lines)
                                else if (event.key===Qt.Key_PageUp) library.point(index-library.lines)
                                else return
                                event.accepted=true
                            }
                            onClicked: {
                                const control=soundmap.presetControl(modelData)
                                presets.close()
                                if (library.artists) {
                                    const link=soundmap.recallArtist(modelData)
                                    if (link) Qt.openUrlExternally(link)
                                } else soundmap.recallEffect(modelData)
                                if (soundmap.unifiedView)
                                    controls.group=control==="reflections" ? 1 :
                                        control==="breadth" || control==="final width" ? 0 : 2
                            }
                        }
                    }
                }
            }
            Item { width: 1; height: presets.gap }
            Command {
                objectName: "factoryRoom"
                text: "default"
                onClicked: { presets.close(); soundmap.recallDefault() }
            }
            Row {
                width: parent.width
                Command {
                    width: parent.width/2
                    leftPadding: 18; rightPadding: 0
                    markerX: actions.width+5
                    offset: parent.y
                    text: "import"
                    onClicked: { presets.close(); loadPreset.open() }
                }
                Command {
                    width: parent.width/2
                    leftPadding: 18; rightPadding: 0
                    markerX: actions.width+x+5
                    offset: parent.y
                    text: "export"
                    onClicked: { presets.close(); savePreset.open() }
                }
            }
        }
        Caption {
            objectName: "listeningCue"
            anchors.bottom: parent.bottom
            x: 20
            width: parent.width-x
            height: presets.cueHeight
            verticalAlignment: Text.AlignVCenter
            opacity: presets.strength(.12)
            color: Theme.widthInk
            text: presets.current && presets.current.parent===records ?
                  soundmap.presetCue(presets.current.text) : ""
        }
        Attention {
            id: selection
            objectName: "presetPair"
            emitting: false
            motion: window.motion && presets.visible && flip>0 && !skim.pressed && !catalog.moving
            readonly property bool naming: presets.current===keepField
            readonly property Item command: naming ? null : presets.current
            // The three squares are the receiver while entering a name.
            focusInk: naming || (keepRow.saved && mark.done<=.18) ? "transparent" : Theme.accent
            readonly property real flip: window.motion ? window.presetDepth : (presets.projecting ? 1 : 0)
            readonly property real menuLeft: presets.x+presets.padding
            readonly property real startY: searchlight.buttonMiddle-presets.y-presets.padding
            goal: Qt.point(naming ? saveNamed.x+mark.x+mark.width/2 : command ? command.markerX : 20, destination)
            projected: Qt.point((1-flip)*(searchlight.buttonSquare.x-menuLeft)+flip*position.x,
                                (1-flip)*startY+flip*position.y)
            destination: presets.currentCenter
        }
    }
}
