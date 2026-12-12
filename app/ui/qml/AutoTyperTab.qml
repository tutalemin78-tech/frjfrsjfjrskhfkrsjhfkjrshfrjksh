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

        // Main switch
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text { text: "" + Theme.tr("AutoTyper"); color: Theme.text; font.pixelSize: 15; font.weight: Font.Bold }
                Text { text: Theme.tr("F1 in chat starts or stops the autotyper"); color: Theme.subtext; font.pixelSize: 12 }
            }
            SmallButton {
                label: backend.autotyper.enabled ? ("⏹ " + Theme.tr("Stop") + " (F1)") : ("▶ " + Theme.tr("Start") + " (F1)")
                fill: backend.autotyper.enabled ? Theme.danger : Theme.accent
                labelColor: "white"
                onClicked: backend.toggleAutotyper()
            }
        }

        // Templates file section
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Templates"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            TextField {
                id: filePathField
                Layout.fillWidth: true; implicitHeight: 34
                text: backend.autotyper.file
                placeholderText: "data/autotyper_lines.txt"
                placeholderTextColor: Theme.subtext
                color: Theme.text; font.pixelSize: 13; leftPadding: 10
                background: Rectangle { radius: 8; color: Theme.panelAlt }
                onEditingFinished: backend.setAutotyper("file", text.trim())
            }
            SmallButton {
                label: "" + Theme.tr("Reload")
                onClicked: backend.reloadAutotyperTemplates()
            }
        }
        Text {
            text: Theme.tr("Templates loaded: {n}").replace("{n}", backend.autotyper.linesCount)
            color: backend.autotyper.linesCount > 0 ? Theme.accent : Theme.danger
            font.pixelSize: 12
        }

        // Order & Speed
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Playback settings"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Order"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            ComboBox {
                id: orderCombo
                implicitWidth: 160
                model: [Theme.tr("Random (shuffle)"), Theme.tr("Sequential")]
                currentIndex: backend.autotyper.order === "shuf" ? 0 : 1
                onActivated: (index) => backend.setAutotyper("order", index === 0 ? "shuf" : "seq")
            }
        }

        // ---------------------------------------------------------------- ОПЕЧАТКИ (ИЗ ОРИГИНАЛЬНОГО АВТОТАЙПЕРА)
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "✏ " + Theme.tr("Typos and errors"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 12
            text: Theme.tr("Errors are not corrected — they stay in the text, creating 100% human-looking typing based on physical keyboard layout.")
        }
        CheckBox {
            text: Theme.tr("Enable typos")
            checked: backend.autotyper.typosOn
            onToggled: backend.setAutotyper("typosOn", checked)
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: backend.autotyper.typosOn
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                Text { text: Theme.tr("Typo chance"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
                Text { text: backend.autotyper.typoChance + "%"; color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
            }
            Slider {
                Layout.fillWidth: true
                from: 1; to: 100; stepSize: 1
                snapMode: Slider.SnapAlways
                value: backend.autotyper.typoChance
                onMoved: backend.setAutotyper("typoChance", Math.round(value))
            }

            RowLayout {
                Layout.fillWidth: true
                Text { text: Theme.tr("Max typos in one word"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
                SpinBox {
                    from: 1; to: 10; value: backend.autotyper.maxWord
                    implicitWidth: 90
                    onValueModified: backend.setAutotyper("maxWord", value)
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Text { text: Theme.tr("Max typos in a message (0 = no limit)"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
                SpinBox {
                    from: 0; to: 99; value: backend.autotyper.maxMsg
                    implicitWidth: 90
                    onValueModified: backend.setAutotyper("maxMsg", value)
                }
            }

            CheckBox {
                text: Theme.tr("Mistakes when hurrying (higher WPM increases swaps and skips)")
                checked: backend.autotyper.hurry
                onToggled: backend.setAutotyper("hurry", checked)
            }

            // Typo types with individual weights
            Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
            Text { text: Theme.tr("Typo types (weight = how often selected)"); color: Theme.text; font.pixelSize: 13; font.weight: Font.Medium }

            // 1. Neighbor
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Neighbor key / miss (дом → сом)")
                    checked: backend.autotyper.onNeighbor
                    onToggled: backend.setAutotyper("onNeighbor", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wNeighbor; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wNeighbor
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wNeighbor", Math.round(value))
                }
            }

            // 2. Swap
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Letter swap (привет → пирвет)")
                    checked: backend.autotyper.onSwap
                    onToggled: backend.setAutotyper("onSwap", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wSwap; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wSwap
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wSwap", Math.round(value))
                }
            }

            // 3. Skip
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Letter skip (машина → машна)")
                    checked: backend.autotyper.onSkip
                    onToggled: backend.setAutotyper("onSkip", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wSkip; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wSkip
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wSkip", Math.round(value))
                }
            }

            // 4. Extra
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Extra neighbor key (машина → машиина)")
                    checked: backend.autotyper.onExtra
                    onToggled: backend.setAutotyper("onExtra", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wExtra; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wExtra
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wExtra", Math.round(value))
                }
            }

            // 5. Double
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Double keypress (текст → ттекст)")
                    checked: backend.autotyper.onDouble
                    onToggled: backend.setAutotyper("onDouble", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wDouble; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wDouble
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wDouble", Math.round(value))
                }
            }

            // 6. Shift
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Shift error (Привет → привет, привЕт)")
                    checked: backend.autotyper.onShift
                    onToggled: backend.setAutotyper("onShift", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wShift; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wShift
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wShift", Math.round(value))
                }
            }

            // 7. Drop
            RowLayout {
                Layout.fillWidth: true
                CheckBox {
                    text: Theme.tr("Forgot last letter (привет → приве)")
                    checked: backend.autotyper.onDrop
                    onToggled: backend.setAutotyper("onDrop", checked)
                    Layout.fillWidth: true
                }
                Text { text: Theme.tr("Weight") + ": " + backend.autotyper.wDrop; color: Theme.subtext; font.pixelSize: 12 }
                Slider {
                    from: 1; to: 100; stepSize: 1; value: backend.autotyper.wDrop
                    implicitWidth: 100
                    onMoved: backend.setAutotyper("wDrop", Math.round(value))
                }
            }
        }

        // Uniqueness & Anti-repetition
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        Text { text: "" + Theme.tr("Legitimacy & Anti-repetition"); color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 12
            text: Theme.tr("Lines sent previously are not repeated within a randomized window. Also, templates similar to what you manually typed are automatically skipped.")
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("History memory window"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: backend.autotyper.historyMin + "–" + backend.autotyper.historyMax + " " + Theme.tr("lines"); color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Text { text: Theme.tr("min"); color: Theme.subtext; font.pixelSize: 12 }
            SpinBox {
                from: 3; to: 25; value: backend.autotyper.historyMin
                implicitWidth: 90
                onValueModified: backend.setAutotyper("historyMin", value)
            }
            Text { text: Theme.tr("max"); color: Theme.subtext; font.pixelSize: 12 }
            SpinBox {
                from: 3; to: 30; value: backend.autotyper.historyMax
                implicitWidth: 90
                onValueModified: backend.setAutotyper("historyMax", Math.max(value, backend.autotyper.historyMin))
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Fuzzy skip threshold (manual typing match)"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: Math.round(backend.autotyper.fuzzyThreshold * 100) + "%"; color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            from: 0.50; to: 0.95; stepSize: 0.01
            snapMode: Slider.SnapAlways
            value: backend.autotyper.fuzzyThreshold
            onMoved: backend.setAutotyper("fuzzyThreshold", Math.round(value * 100) / 100)
        }

        // Delay between lines
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        RowLayout {
            Layout.fillWidth: true
            Text { text: Theme.tr("Pause between lines (when queue is empty)"); color: Theme.text; font.pixelSize: 13; Layout.fillWidth: true }
            Text { text: (backend.autotyper.lineDelayS || 1.0).toFixed(1) + " " + Theme.tr("s"); color: Theme.accent; font.pixelSize: 13; font.weight: Font.Bold }
        }
        Slider {
            Layout.fillWidth: true
            from: 0.4; to: 5.0; stepSize: 0.1
            snapMode: Slider.SnapAlways
            value: backend.autotyper.lineDelayS || 1.0
            onMoved: backend.setAutotyper("lineDelayS", Math.round(value * 10) / 10)
        }

        Item { Layout.preferredHeight: 14 }
    }
}
