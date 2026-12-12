import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ScrollView {
    id: root
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    property int expandedIndex: -1
    property string statusError: ""

    ColumnLayout {
        x: 18
        width: root.availableWidth - 36
        spacing: 12
        Item { Layout.preferredHeight: 4 }

        // Triggers Header
        Text { text: "" + Theme.tr("Triggers"); color: Theme.text; font.pixelSize: 15; font.weight: Font.Bold }
        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 12
            text: Theme.tr("When someone writes a trigger word in the active chat, the bot finishes the current line, pauses the queue, chunks the response like in Combo mode at the configured speed, and alternates up to 50 responses without repeating the last 5.")
        }

        CheckBox {
            text: Theme.tr("Triggers enabled")
            checked: backend.extras.triggersEnabled
            onToggled: backend.setTriggersEnabled(checked)
        }

        // Existing rules list
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Rules: {n}").replace("{n}", backend.triggersModel.count || 0); color: Theme.subtext; font.pixelSize: 13; font.weight: Font.Medium }
            Item { Layout.fillWidth: true }
        }

        Repeater {
            model: backend.triggersModel
            delegate: Rectangle {
                id: trigCard
                Layout.fillWidth: true
                implicitHeight: cardCol.implicitHeight + 16
                radius: 10
                color: Theme.panelAlt
                border.width: expanded ? 1.5 : 0
                border.color: Theme.accent
                property int trigIndex: model.realIndex
                property string trigWord: model.trigger || ""
                property string trigMode: model.mode || "equals"
                property string trigReply: model.reply || ""
                property var trigReplies: model.replies || []
                property int trigRepliesCount: model.repliesCount || (trigReplies ? trigReplies.length : 1)
                property int trigWpm: model.wpm || 0
                property real trigDelayS: model.delayS !== undefined ? model.delayS : 1.5
                readonly property bool expanded: root.expandedIndex === trigIndex

                ColumnLayout {
                    id: cardCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 10
                    spacing: 8

                    // Header row
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            text: "" + trigCard.trigWord
                            color: Theme.text
                            font.pixelSize: 14; font.weight: Font.Bold
                        }

                        Rectangle {
                            implicitWidth: modeLbl.implicitWidth + 10; implicitHeight: 22; radius: 4
                            color: Theme.panel
                            Text { id: modeLbl; anchors.centerIn: parent; text: trigCard.trigMode; color: Theme.accent; font.pixelSize: 11; font.weight: Font.Medium }
                        }

                        Rectangle {
                            implicitWidth: cntLbl.implicitWidth + 10; implicitHeight: 22; radius: 4
                            color: Theme.panel
                            Text {
                                id: cntLbl
                                anchors.centerIn: parent
                                text: trigCard.trigRepliesCount + " / 50 " + Theme.tr("replies")
                                color: Theme.subtext; font.pixelSize: 11
                            }
                        }

                        Item { Layout.fillWidth: true }

                        SmallButton {
                            label: trigCard.expanded ? ("▲ " + Theme.tr("Hide")) : ("▼ " + Theme.tr("Replies"))
                            fill: Theme.panel; labelColor: Theme.accent
                            onClicked: root.expandedIndex = trigCard.expanded ? -1 : trigCard.trigIndex
                        }

                        IconButton {
                            icon: "✕"; size: 28; iconSize: 14
                            tip: Theme.tr("Delete trigger")
                            onClicked: {
                                if (root.expandedIndex === trigCard.trigIndex) root.expandedIndex = -1
                                else if (root.expandedIndex > trigCard.trigIndex) root.expandedIndex -= 1
                                backend.removeTrigger(trigCard.trigIndex)
                            }
                        }
                    }

                    // Quick preview of first reply
                    Text {
                        visible: !trigCard.expanded
                        text: "→ " + trigCard.trigReply
                        color: Theme.subtext
                        font.pixelSize: 12
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }

                    // Expanded section: up to 50 replies, custom WPM, delay
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: trigCard.expanded
                        spacing: 6

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }

                        // Speed & Delay controls
                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            Text { text: Theme.tr("Speed (WPM):"); color: Theme.subtext; font.pixelSize: 12 }
                            SpinBox {
                                id: cardWpmBox
                                from: 0; to: 600; stepSize: 20
                                value: trigCard.trigWpm
                                implicitWidth: 100
                                onValueModified: backend.setTriggerSpeed(trigCard.trigIndex, value, cardDelayBox.value / 10.0)
                            }
                            Text { text: cardWpmBox.value === 0 ? ("(" + Theme.tr("Chat speed") + ")") : "WPM"; color: Theme.subtext; font.pixelSize: 11 }

                            Item { Layout.fillWidth: true }

                            Text { text: Theme.tr("Delay:"); color: Theme.subtext; font.pixelSize: 12 }
                            SpinBox {
                                id: cardDelayBox
                                from: 0; to: 100
                                value: Math.round(trigCard.trigDelayS * 10)
                                implicitWidth: 90
                                onValueModified: backend.setTriggerSpeed(trigCard.trigIndex, cardWpmBox.value, value / 10.0)
                            }
                            Text { text: (cardDelayBox.value / 10.0).toFixed(1) + " " + Theme.tr("s"); color: Theme.accent; font.pixelSize: 12 }
                        }

                        // List of replies
                        Text { text: Theme.tr("Response templates (alternated, no repeat in last 7):"); color: Theme.text; font.pixelSize: 12; font.weight: Font.Medium }

                        Repeater {
                            model: trigCard.trigReplies
                            delegate: Rectangle {
                                required property string modelData
                                required property int index
                                Layout.fillWidth: true
                                implicitHeight: 30
                                radius: 6
                                color: Theme.panel
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 6
                                    spacing: 6
                                    Text { text: (index + 1) + "."; color: Theme.accent; font.pixelSize: 11; font.weight: Font.Bold }
                                    Text {
                                        text: modelData
                                        color: Theme.text
                                        font.pixelSize: 12
                                        Layout.fillWidth: true
                                        elide: Text.ElideRight
                                    }
                                    IconButton {
                                        icon: "✕"; size: 22; iconSize: 10
                                        tip: Theme.tr("Remove template")
                                        visible: trigCard.trigRepliesCount > 1
                                        onClicked: backend.removeTriggerReply(trigCard.trigIndex, index)
                                    }
                                }
                            }
                        }

                        // Add another reply template to this trigger
                        RowLayout {
                            Layout.fillWidth: true; spacing: 6
                            visible: trigCard.trigRepliesCount < 50
                            TextField {
                                id: newRepInput
                                Layout.fillWidth: true; implicitHeight: 32
                                placeholderText: Theme.tr("Add another reply template…")
                                placeholderTextColor: Theme.subtext
                                color: Theme.text; font.pixelSize: 13; leftPadding: 8
                                background: Rectangle { radius: 6; color: Theme.panel }
                                onAccepted: {
                                    if (text.trim() !== "") {
                                        var err = backend.addTriggerReply(trigCard.trigIndex, text.trim())
                                        if (err === "") { text = ""; root.statusError = "" }
                                        else root.statusError = err
                                    }
                                }
                            }
                            SmallButton {
                                label: "+ " + Theme.tr("Add reply")
                                fill: Theme.accent; labelColor: "white"
                                onClicked: {
                                    if (newRepInput.text.trim() !== "") {
                                        var err = backend.addTriggerReply(trigCard.trigIndex, newRepInput.text.trim())
                                        if (err === "") { newRepInput.text = ""; root.statusError = "" }
                                        else root.statusError = err
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // Add new trigger section
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "➕ " + Theme.tr("Add new trigger"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }

        RowLayout {
            Layout.fillWidth: true; spacing: 8
            TextField {
                id: trigField
                Layout.fillWidth: true; implicitHeight: 36
                placeholderText: Theme.tr("Trigger word (e.g. 123)")
                placeholderTextColor: Theme.subtext
                color: Theme.text; font.pixelSize: 14; leftPadding: 10
                background: Rectangle { radius: 8; color: Theme.panelAlt }
            }
            ComboBox {
                id: modeBox; implicitWidth: 130
                model: ["equals", "contains", "starts"]
            }
        }

        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Text { text: Theme.tr("Response speed:"); color: Theme.subtext; font.pixelSize: 12 }
            SpinBox {
                id: newTrigWpm
                from: 0; to: 600; stepSize: 20; value: 0
                implicitWidth: 95
            }
            Text { text: newTrigWpm.value === 0 ? Theme.tr("Default") : (newTrigWpm.value + " WPM"); color: Theme.accent; font.pixelSize: 12 }

            Item { Layout.fillWidth: true }

            Text { text: Theme.tr("Delay:"); color: Theme.subtext; font.pixelSize: 12 }
            SpinBox {
                id: newTrigDelay
                from: 0; to: 100; value: 15
                implicitWidth: 85
            }
            Text { text: (newTrigDelay.value / 10.0).toFixed(1) + " " + Theme.tr("s"); color: Theme.accent; font.pixelSize: 12 }
        }

        TextArea {
            id: repField
            Layout.fillWidth: true; implicitHeight: 70
            placeholderText: Theme.tr("Response template (enter multiple templates separated by new lines, up to 50)")
            placeholderTextColor: Theme.subtext
            wrapMode: TextArea.Wrap
            color: Theme.text; font.pixelSize: 13; leftPadding: 10; topPadding: 8
            background: Rectangle { radius: 8; color: Theme.panelAlt }
        }

        Text {
            Layout.fillWidth: true
            visible: root.statusError !== ""
            text: root.statusError
            color: Theme.danger
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            SmallButton {
                label: Theme.tr("Add trigger")
                fill: Theme.accent; labelColor: "white"
                onClicked: {
                    var err = backend.addTriggerFull(trigField.text.trim(), repField.text.trim(), modeBox.currentText,
                                                     newTrigWpm.value, newTrigDelay.value / 10.0)
                    if (err === "") {
                        trigField.text = ""
                        repField.text = ""
                        root.statusError = ""
                    } else {
                        root.statusError = err
                    }
                }
            }
        }

        // Stealth (Hide online status)
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Stealth"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        CheckBox {
            text: Theme.tr("Hide online status")
            checked: backend.extras.hideOnline
            onToggled: backend.setHideOnline(checked)
        }

        Item { Layout.preferredHeight: 14 }
    }
}
