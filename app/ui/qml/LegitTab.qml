import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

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

        // Master switch
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text { text: "" + Theme.tr("Humanization & Legit"); color: Theme.text; font.pixelSize: 15; font.weight: Font.Bold }
                Text { text: Theme.tr("Master toggle activates all human-like typing behaviors at once"); color: Theme.subtext; font.pixelSize: 12 }
            }
            SmallButton {
                label: backend.legit.enabled ? ("✓ " + Theme.tr("Active")) : Theme.tr("Turn ON")
                fill: backend.legit.enabled ? "#2ecc71" : Theme.accent
                labelColor: "white"
                onClicked: backend.toggleHumanize()
            }
        }

        CheckBox {
            text: Theme.tr("Enable Humanize (Legit typing)")
            checked: backend.legit.enabled
            onToggled: backend.toggleHumanize()
        }

        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 12
            text: Theme.tr("Makes typing appear 100% realistic and human even at 400 WPM. All individual options below are enabled simultaneously by the 'Humanize' button.")
        }

        // Race mode ("Гонка" / ебашинг)
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text { text: "" + Theme.tr("Race mode (Rush / Outpace opponent)"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Bold }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    color: Theme.subtext; font.pixelSize: 12
                    text: Theme.tr("Speed competition: write at maximum speed without delays to overwhelm the opponent (send 3 messages while they write 2).")
                }
            }
            SmallButton {
                label: backend.legit.raceMode ? ("" + Theme.tr("Race ON")) : Theme.tr("Start Race")
                fill: backend.legit.raceMode ? "#e74c3c" : Theme.panelAlt
                labelColor: backend.legit.raceMode ? "white" : Theme.text
                onClicked: backend.toggleRaceMode()
            }
        }

        // Detailed humanization options
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Humanization parameters"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }

        // Intensity slider
        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Speed variation (jitter) ±"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.legit.intensityPct + "%"; color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            from: 5; to: 40; stepSize: 1
            snapMode: Slider.SnapAlways
            value: backend.legit.intensityPct
            onMoved: backend.setLegit("intensity_pct", Math.round(value))
        }

        // Reaction / reading delay
        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Thinking / reaction delay before replying"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.legit.reactionDelayS.toFixed(1) + " " + Theme.tr("s"); color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            from: 0.0; to: 3.0; stepSize: 0.1
            snapMode: Slider.SnapAlways
            value: backend.legit.reactionDelayS
            onMoved: backend.setLegit("reaction_delay_s", Math.round(value * 10) / 10)
        }

        // Checkboxes for fine-grained realism
        CheckBox {
            text: Theme.tr("Punctuation pauses (natural breath at commas, dots, dashes)")
            checked: backend.legit.punctuationPause
            onToggled: backend.setLegit("punctuation_pause", checked)
        }

        CheckBox {
            text: Theme.tr("Long & complex words take naturally more time")
            checked: backend.legit.complexWordDelay
            onToggled: backend.setLegit("complex_word_delay", checked)
        }

        CheckBox {
            text: Theme.tr("Rhythmic burst cadence (natural 2-4 word typing bursts)")
            checked: backend.legit.burstCadence
            onToggled: backend.setLegit("burst_cadence", checked)
        }

        CheckBox {
            text: Theme.tr("Micro-jitter per keystroke (anti-metronome)")
            checked: backend.legit.microJitter
            onToggled: backend.setLegit("micro_jitter", checked)
        }

        Item { Layout.preferredHeight: 14 }
    }
}
