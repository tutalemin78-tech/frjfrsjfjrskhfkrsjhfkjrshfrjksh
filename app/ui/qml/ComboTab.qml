import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// "Combo" tab: speed, message size (auto / manual), behaviour, endurance (FloodWait protection),
// MANDATORY rules (read-only), presets, statistics.
ScrollView {
    id: root
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

    ColumnLayout {
        x: 18
        width: root.availableWidth - 36
        spacing: 12

        Item { Layout.preferredHeight: 4 }

        // ---------------------------------------------------------------- speed
        Text { text: Theme.tr("Speed (words per minute)"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        WpmSlider { Layout.fillWidth: true }

        // ---------------------------------------------------------------- message size
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: Theme.tr("Message size"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        RowLayout {
            spacing: 8
            SmallButton {
                label: "" + Theme.tr("Auto")
                fill: backend.combo.autoSize ? Theme.accent : Theme.panelAlt
                labelColor: backend.combo.autoSize ? "white" : Theme.text
                onClicked: backend.setCombo("auto_size", true)
            }
            SmallButton {
                label: "✋ " + Theme.tr("Manual")
                fill: !backend.combo.autoSize ? Theme.accent : Theme.panelAlt
                labelColor: !backend.combo.autoSize ? "white" : Theme.text
                onClicked: backend.setCombo("auto_size", false)
            }
        }
        // --- auto: a message about every N seconds
        ColumnLayout {
            Layout.fillWidth: true
            visible: backend.combo.autoSize
            spacing: 6
            RowLayout {
                Layout.fillWidth: true
                Text { text: Theme.tr("A message about every"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
                Text { text: backend.combo.intervalS.toFixed(1) + " " + Theme.tr("s"); color: Theme.accent; font.pixelSize: 14; font.weight: Font.Bold }
            }
            Slider {
                Layout.fillWidth: true
                from: 0.5; to: 4.0; stepSize: 0.1
                snapMode: Slider.SnapAlways
                value: backend.combo.intervalS
                onMoved: backend.setCombo("interval_s", Math.round(value * 10) / 10)
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.subtext; font.pixelSize: 12
                text: Theme.tr("≈ {a}–{b} words per message").replace("{a}", backend.combo.autoMin).replace("{b}", backend.combo.autoMax)
                      + " · " + Theme.tr("real interval about {x} s (the Telegram rate limit can stretch it)").replace("{x}", backend.combo.effInterval.toFixed(1))
            }
        }
        // --- manual: from / to words
        RowLayout {
            Layout.fillWidth: true
            visible: !backend.combo.autoSize
            spacing: 8
            Text { text: Theme.tr("from"); color: Theme.subtext; font.pixelSize: 13 }
            SpinBox { from: 1; to: 200; editable: true; implicitWidth: 100; value: backend.combo.minW; onValueModified: backend.setCombo("min_words", value) }
            Text { text: Theme.tr("to"); color: Theme.subtext; font.pixelSize: 13 }
            SpinBox { from: 1; to: 200; editable: true; implicitWidth: 100; value: backend.combo.maxW; onValueModified: backend.setCombo("max_words", value) }
            Text { text: Theme.tr("words"); color: Theme.subtext; font.pixelSize: 13 }
        }

        // ---------------------------------------------------------------- behaviour
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        CheckBox {
            text: Theme.tr("Humanize (random rhythm, exact total time)")
            checked: backend.combo.humanize
            onToggled: backend.setCombo("humanize", checked)
        }
        // Humanize intensity slider
        RowLayout {
            Layout.fillWidth: true
            visible: backend.combo.humanize
            Text { text: Theme.tr("Humanize intensity") + " ±"; color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.combo.humanizePct + "%"; color: Theme.accent; font.pixelSize: 14; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            visible: backend.combo.humanize
            from: 5; to: 40; stepSize: 1
            snapMode: Slider.SnapAlways
            value: backend.combo.humanizePct
            onMoved: backend.setCombo("humanize_pct", Math.round(value))
        }
        // Reaction delay
        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Reaction delay before new burst"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.combo.reactionS.toFixed(1) + " " + Theme.tr("s"); color: Theme.accent; font.pixelSize: 14; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            from: 0; to: 5; stepSize: 0.1
            snapMode: Slider.SnapAlways
            value: backend.combo.reactionS
            onMoved: backend.setCombo("reaction_s", Math.round(value * 10) / 10)
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 12
            text: Theme.tr("0 = instant start, > 0 = simulates reading time before you reply")
        }
        CheckBox {
            text: Theme.tr("Short messages (1-2 words) go out instantly when the queue is empty")
            checked: backend.combo.instantSingle
            onToggled: backend.setCombo("instant_single", checked)
        }
        CheckBox {
            text: Theme.tr("Reply to all chunks")
            checked: backend.combo.replyAll
            onToggled: backend.setCombo("reply_all", checked)
        }
        CheckBox {
            text: Theme.tr("Separate settings for each chat")
            checked: backend.combo.perChat
            onToggled: backend.setPerChat(checked)
        }
        CheckBox {
            text: Theme.tr("Show accuracy overlay")
            checked: backend.ui.debug
            onToggled: backend.setOption("debug", checked)
        }

        // ---------------------------------------------------------------- endurance
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Endurance (FloodWait protection)"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 12
            text: Theme.tr("Telegram limits the number of messages, not words. Messages are spaced so it never stops you; in auto mode the message size is planned for that. Chunks are never glued together, except when the network is badly behind.")
        }
        CheckBox {
            text: Theme.tr("Enabled")
            checked: backend.combo.guardEnabled
            onToggled: backend.setGuard("enabled", checked)
        }
        RowLayout {
            Layout.fillWidth: true
            opacity: backend.combo.guardEnabled ? 1 : 0.5
            Text { text: Theme.tr("Burst: messages in a row"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.combo.guardBurst; color: Theme.accent; font.pixelSize: 14; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            enabled: backend.combo.guardEnabled
            from: 3; to: 60; stepSize: 1
            snapMode: Slider.SnapAlways
            value: backend.combo.guardBurst
            onMoved: backend.setGuard("burst", Math.round(value))
        }
        RowLayout {
            Layout.fillWidth: true
            opacity: backend.combo.guardEnabled ? 1 : 0.5
            Text { text: Theme.tr("Sustained limit: messages per minute"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.combo.guardPerMinute; color: Theme.accent; font.pixelSize: 14; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            enabled: backend.combo.guardEnabled
            from: 6; to: 120; stepSize: 1
            snapMode: Slider.SnapAlways
            value: backend.combo.guardPerMinute
            onMoved: backend.setGuard("per_minute", Math.round(value))
        }

        // ---------------------------------------------------------------- mandatory rules: always on
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Mandatory rules"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        Repeater {
            model: backend.rules
            delegate: ColumnLayout {
                Layout.fillWidth: true
                spacing: 0
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    CheckBox {
                        checked: modelData.enabled
                        enabled: false                     // locked: the rule cannot be turned off
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "" + modelData.title
                        color: Theme.text; opacity: 0.8
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                    }
                }
                Text {
                    text: Theme.tr("This rule cannot be turned off")
                    color: Theme.subtext; font.pixelSize: 12
                    leftPadding: 40
                }
            }
        }

        // ---------------------------------------------------------------- presets
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: Theme.tr("Presets"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            ComboBox {
                id: presetBox
                Layout.fillWidth: true
                model: backend.combo.presets
            }
            SmallButton { label: Theme.tr("Load"); onClicked: if (presetBox.currentText !== "") backend.loadPreset(presetBox.currentText) }
            SmallButton { label: Theme.tr("Delete"); fill: Theme.danger; labelColor: "white"; onClicked: if (presetBox.currentText !== "") backend.deletePreset(presetBox.currentText) }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            TextField {
                id: presetName
                Layout.fillWidth: true; implicitHeight: 34
                placeholderText: Theme.tr("Preset name")
                placeholderTextColor: Theme.subtext
                color: Theme.text; font.pixelSize: 14; leftPadding: 10
                background: Rectangle { radius: 8; color: Theme.panelAlt }
            }
            SmallButton {
                label: Theme.tr("Save current")
                fill: Theme.accent; labelColor: "white"
                onClicked: { if (presetName.text.trim() !== "") { backend.savePreset(presetName.text); presetName.text = "" } }
            }
        }

        // ---------------------------------------------------------------- stats
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text {
            Layout.fillWidth: true
            text: backend.ui.statsText !== "" ? backend.ui.statsText : Theme.tr("No statistics yet")
            color: Theme.subtext; font.pixelSize: 12; wrapMode: Text.WordWrap
        }
        Item { Layout.preferredHeight: 10 }
    }
}
