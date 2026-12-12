import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "."

// Bottom area: reply/edit bar, attachments preview, "Typing:" panel, queue, Combo strip and input row.
Rectangle {
    id: root
    color: Theme.panel
    height: col.height
    property alias inputFocused: input.activeFocus
    readonly property bool popupOpen: wpmPopup.visible
    readonly property bool editing: backend.ui.editTarget > 0
    readonly property bool hasContent: input.text.trim() !== "" || backend.ui.attachments.length > 0 || editing

    function focusInput() { input.forceActiveFocus() }
    function beginEdit(id) {
        var t = backend.startEdit(id)
        if (t !== "") { input.text = t; input.forceActiveFocus(); input.cursorPosition = input.length }
    }
    function doSend(now, whole) {
        var t = input.text
        if (!root.hasContent) return
        if (backend.flood.active && !root.editing) {
            backend.send(t)            // backend shakes the FloodWait banner; nothing is queued
            return
        }
        backend.recordManualInput(t)
        if (whole) backend.sendWhole(t)
        else if (now) backend.sendNow(t)
        else backend.send(t)
        input.text = ""
    }

    Column {
        id: col
        width: parent.width

        Rectangle { width: parent.width; height: 1; color: Theme.divider }

        // ---- reply / edit bar
        Item {
            id: replyBar
            width: parent.width
            readonly property bool shown: backend.ui.hasReply || root.editing
            height: shown ? 50 : 0
            visible: height > 0.5
            clip: true
            Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            Rectangle { x: 14; y: 8; width: 3; height: 34; radius: 1.5; color: Theme.accent }
            Text { x: 26; y: 7; color: Theme.accent; font.pixelSize: 13; font.weight: Font.Medium
                text: root.editing ? "✎ " + Theme.tr("Editing message") : "↩ " + Theme.tr("Reply to") + " " + backend.ui.replyTarget.sender }
            Text { x: 26; y: 26; width: parent.width - 80; elide: Text.ElideRight; color: Theme.subtext; font.pixelSize: 13
                text: root.editing ? "" : backend.ui.replyTarget.text }
            IconButton {
                anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                size: 32; iconSize: 14; icon: "✕"
                onClicked: { if (root.editing) { backend.cancelEdit(); input.text = "" } else backend.cancelReply() }
            }
        }

        // ---- attachments preview
        Item {
            id: attBar
            width: parent.width
            readonly property bool shown: backend.ui.attachments.length > 0
            height: shown ? 100 : 0
            visible: height > 0.5
            clip: true
            Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            ListView {
                anchors.fill: parent; anchors.margins: 8
                orientation: ListView.Horizontal
                spacing: 8
                clip: true
                model: backend.ui.attachments
                delegate: Rectangle {
                    required property var modelData
                    required property int index
                    width: 84; height: 84; radius: 10; color: Theme.panelAlt; clip: true
                    Image {
                        anchors.fill: parent; visible: modelData.isImage
                        source: modelData.isImage ? modelData.source : ""
                        fillMode: Image.PreserveAspectCrop; asynchronous: true; sourceSize.width: 200
                    }
                    Column {
                        visible: !modelData.isImage
                        anchors.centerIn: parent; width: parent.width - 8; spacing: 4
                        Text { anchors.horizontalCenter: parent.horizontalCenter; text: ""; font.pixelSize: 26 }
                        Text { width: parent.width; text: modelData.name; elide: Text.ElideMiddle; horizontalAlignment: Text.AlignHCenter; color: Theme.text; font.pixelSize: 11 }
                    }
                    Rectangle {
                        anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 4
                        width: 22; height: 22; radius: 11; color: "#99000000"
                        Text { anchors.centerIn: parent; text: "✕"; color: "white"; font.pixelSize: 11 }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.removeAttachment(index) }
                    }
                }
            }
        }

        TypingBar { width: parent.width }
        QueuePanel { width: parent.width }

        // ---- Combo strip
        Item {
            width: parent.width
            height: 46
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 14; anchors.rightMargin: 12
                spacing: 8

                Rectangle {
                    id: comboBtn
                    Layout.preferredWidth: 108; Layout.preferredHeight: 32
                    radius: 16
                    property real s: 1
                    scale: s
                    Behavior on s { SpringAnimation { spring: 5.5; damping: 0.2; epsilon: 0.002 } }
                    color: backend.combo.enabled ? Theme.accent : Theme.panelAlt
                    Behavior on color { ColorAnimation { duration: 160 } }
                    Row {
                        anchors.centerIn: parent; spacing: 7
                        Rectangle {
                            id: dot
                            width: 10; height: 10; radius: 5
                            anchors.verticalCenter: parent.verticalCenter
                            color: backend.combo.enabled ? "#7dffb0" : Theme.subtext
                        }
                        Text { text: "" + Theme.tr("Combo"); color: backend.combo.enabled ? "white" : Theme.text; font.pixelSize: 14; font.weight: Font.Bold; anchors.verticalCenter: parent.verticalCenter }
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: { backend.toggleCombo(); comboBtn.s = 1.18; kick.restart() }
                    }
                    Timer { id: kick; interval: 70; onTriggered: comboBtn.s = 1 }
                }

                Text { visible: !backend.combo.autoSize; text: Theme.tr("from"); color: Theme.subtext; font.pixelSize: 13 }
                SpinBox {
                    id: minBox
                    visible: !backend.combo.autoSize
                    from: 1; to: 200; editable: true
                    implicitWidth: 92; implicitHeight: 32
                    value: backend.combo.minW
                    onValueModified: backend.setCombo("min_words", value)
                }
                Text { visible: !backend.combo.autoSize; text: Theme.tr("to"); color: Theme.subtext; font.pixelSize: 13 }
                SpinBox {
                    id: maxBox
                    visible: !backend.combo.autoSize
                    from: 1; to: 200; editable: true
                    implicitWidth: 92; implicitHeight: 32
                    value: backend.combo.maxW
                    onValueModified: backend.setCombo("max_words", value)
                }
                Text { visible: !backend.combo.autoSize; text: Theme.tr("words"); color: Theme.subtext; font.pixelSize: 13 }
                Text {
                    visible: backend.combo.autoSize
                    text: "" + backend.combo.autoMin + "–" + backend.combo.autoMax + " " + Theme.tr("words")
                    color: Theme.subtext; font.pixelSize: 13
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.openSettings(0) }
                }
                // speed: always visible, click = big slider with a live value, wheel = +-5
                Rectangle {
                    id: wpmPill
                    implicitWidth: pillText.implicitWidth + 24; implicitHeight: 30; radius: 15
                    color: pillMa.containsMouse ? Theme.hover : Theme.panelAlt
                    border.width: 1; border.color: Theme.accent
                    opacity: backend.combo.enabled ? 1 : 0.7
                    Text { id: pillText; anchors.centerIn: parent; text: "" + backend.combo.wpm + " WPM"; color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
                    MouseArea { id: pillMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: wpmPopup.open() }
                    WheelHandler {
                        onWheel: (e) => backend.setCombo("wpm", Math.max(30, Math.min(600, backend.combo.wpm + (e.angleDelta.y > 0 ? 5 : -5))))
                    }
                }

                // Master Humanization button (one button activates all legit humanization settings)
                Rectangle {
                    id: humanizeBtn
                    implicitWidth: humText.implicitWidth + 20; implicitHeight: 30; radius: 15
                    color: backend.legit.enabled ? "#2ecc71" : Theme.panelAlt
                    border.width: 1; border.color: backend.legit.enabled ? "#27ae60" : Theme.divider
                    Behavior on color { ColorAnimation { duration: 140 } }
                    Text {
                        id: humText
                        anchors.centerIn: parent
                        text: "" + Theme.tr("Humanize")
                        color: backend.legit.enabled ? "white" : Theme.text
                        font.pixelSize: 12; font.weight: Font.Bold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: backend.toggleHumanize()
                    }
                }

                // Race mode button ("Гонка" / ебашинг)
                Rectangle {
                    id: raceBtn
                    implicitWidth: raceText.implicitWidth + 20; implicitHeight: 30; radius: 15
                    color: backend.legit.raceMode ? "#e74c3c" : Theme.panelAlt
                    border.width: 1; border.color: backend.legit.raceMode ? "#c0392b" : Theme.divider
                    Behavior on color { ColorAnimation { duration: 140 } }
                    Text {
                        id: raceText
                        anchors.centerIn: parent
                        text: "" + Theme.tr("Race")
                        color: backend.legit.raceMode ? "white" : Theme.text
                        font.pixelSize: 12; font.weight: Font.Bold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: backend.toggleRaceMode()
                    }
                }

                Item { Layout.fillWidth: true }
                IconButton {
                    icon: "≡"; size: 34; iconSize: 18; tip: Theme.tr("Settings")
                    onClicked: backend.openSettings(0)
                }
            }
        }

        // ---- input row
        Item {
            id: inputRow
            width: parent.width
            height: Math.max(58, inputBox.height + 14)

            IconButton {
                id: attach
                icon: "+"; size: 42; iconSize: 21; tip: Theme.tr("Attach files")
                anchors.left: parent.left; anchors.leftMargin: 8; anchors.bottom: parent.bottom; anchors.bottomMargin: 8
                onClicked: fileDialog.open()
            }
            Rectangle {
                id: inputBox
                anchors.left: attach.right; anchors.right: sendBtn.left
                anchors.leftMargin: 6; anchors.rightMargin: 8
                anchors.bottom: parent.bottom; anchors.bottomMargin: 8
                height: Math.min(170, Math.max(42, flick.contentHeight + 14))
                radius: 21
                color: Theme.panelAlt
                border.width: input.activeFocus ? 1.5 : 0
                border.color: Theme.accent
                Behavior on height { NumberAnimation { duration: 100 } }

                Flickable {
                    id: flick
                    anchors.fill: parent
                    anchors.leftMargin: 16; anchors.rightMargin: 46
                    anchors.topMargin: 2; anchors.bottomMargin: 2
                    contentWidth: width
                    contentHeight: input.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    TextArea.flickable: TextArea {
                        id: input
                        placeholderText: backend.flood.active ? Theme.tr("You cannot write right now…") : Theme.tr("Write a message…")
                        placeholderTextColor: Theme.subtext
                        wrapMode: TextArea.Wrap
                        color: Theme.text
                        font.pixelSize: 15
                        background: null
                        selectByMouse: true
                        topPadding: 10; bottomPadding: 10; leftPadding: 0
                        property string editOriginal: ""
                        Keys.onReleased: (event) => { if (event.key === Qt.Key_Alt && !event.isAutoRepeat) backend.altHold(false) }
                        onActiveFocusChanged: if (!activeFocus) backend.altHold(false)
                        Keys.onPressed: (event) => {
                            if (event.key === Qt.Key_Alt && !event.isAutoRepeat) backend.altHold(true)
                            if (root.editing && (event.key === Qt.Key_Up || event.key === Qt.Key_Down)
                                    && event.modifiers === Qt.NoModifier && input.text === input.editOriginal) {
                                var nid = backend.neighborEditableId(event.key === Qt.Key_Up ? 1 : -1)
                                if (nid > 0) { root.beginEdit(nid); input.editOriginal = input.text }
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                                if (event.modifiers & Qt.AltModifier) {
                                    root.doSend(false, true); event.accepted = true
                                } else if (event.modifiers & Qt.ControlModifier) {
                                    root.doSend(true, false); event.accepted = true
                                } else if (!(event.modifiers & Qt.ShiftModifier)) {
                                    root.doSend(false, false); event.accepted = true
                                }
                            } else if (event.key === Qt.Key_F1) {
                                backend.toggleAutotyper()
                                event.accepted = true
                            } else if (event.matches(StandardKey.Paste)) {
                                if (backend.clipboardHasAttachment()) { backend.pasteClipboard(); event.accepted = true }
                            } else if (event.key === Qt.Key_Up && event.modifiers === Qt.NoModifier
                                       && input.text === "" && !root.editing && backend.ui.attachments.length === 0) {
                                // like Telegram Desktop: Up in an empty input edits your last message
                                var lastId = backend.lastEditableId()
                                if (lastId > 0) { root.beginEdit(lastId); input.editOriginal = input.text; event.accepted = true }
                            } else if (event.key === Qt.Key_Escape) {
                                if (root.editing) { backend.cancelEdit(); input.text = "" }
                                else if (backend.ui.hasReply) backend.cancelReply()
                                event.accepted = true
                            }
                        }
                    }
                    ScrollBar.vertical: ScrollBar {}
                }
            }
            Rectangle {
                id: sendBtn
                width: 46; height: 46; radius: 23
                anchors.right: parent.right; anchors.rightMargin: 10
                anchors.bottom: parent.bottom; anchors.bottomMargin: 6
                color: root.hasContent ? Theme.accent : "transparent"
                Behavior on color { ColorAnimation { duration: 140 } }
                scale: sma.pressed ? 0.9 : 1
                Behavior on scale { NumberAnimation { duration: 90 } }
                Text {
                    anchors.centerIn: parent
                    text: root.hasContent ? "➤" : "●"
                    color: root.hasContent ? "white" : Theme.subtext
                    font.pixelSize: root.hasContent ? 20 : 22
                }
                MouseArea {
                    id: sma
                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (root.hasContent) root.doSend(false)
                        else backend.toast(Theme.tr("Voice recording is not available in this version."))
                    }
                }
            }
        }
    }

    // big speed control (opened by the "300 WPM" pill)
    Popup {
        id: wpmPopup
        parent: Overlay.overlay
        anchors.centerIn: Overlay.overlay
        modal: true
        dim: false
        padding: 18
        width: Math.min(430, (Overlay.overlay ? Overlay.overlay.width : 430) - 40)
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle { radius: 14; color: Theme.panel; border.color: Theme.divider }
        contentItem: ColumnLayout {
            spacing: 8
            Text { text: "" + Theme.tr("Speed (words per minute)"); color: Theme.text; font.pixelSize: 15; font.weight: Font.Bold }
            WpmSlider { Layout.fillWidth: true }
        }
    }

    FileDialog {
        id: fileDialog
        fileMode: FileDialog.OpenFiles
        title: Theme.tr("Attach files")
        onAccepted: backend.addFiles(selectedFiles)
    }
}
