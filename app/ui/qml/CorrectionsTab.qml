import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// "Errors" tab: typo -> right word pairs. Every outgoing text is corrected automatically (case is kept).
Item {
    id: root
    property string status: ""
    property bool statusError: false

    function addRule() {
        var err = backend.addCorrection(wrongField.text, rightField.text)
        if (err !== "") { root.status = err; root.statusError = true; return }
        root.status = ""
        wrongField.text = ""
        rightField.text = ""
        wrongField.forceActiveFocus()
    }
    function saveRow(index, wf, rf, oldWrong, oldRight) {
        if (wf.text === oldWrong && rf.text === oldRight) return
        var err = backend.updateCorrection(index, wf.text, rf.text)
        if (err !== "") {
            root.status = err; root.statusError = true
            wf.text = oldWrong; rf.text = oldRight
        } else {
            root.status = ""
        }
    }

    component Field: TextField {
        implicitHeight: 38
        color: Theme.text; font.pixelSize: 14
        leftPadding: 10
        placeholderTextColor: Theme.subtext
        selectByMouse: true
        background: Rectangle { radius: 8; color: Theme.panelAlt; border.width: parent.activeFocus ? 2 : 0; border.color: Theme.accent }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 10

        Text { text: "✏ " + Theme.tr("Typo auto-correction"); color: Theme.text; font.pixelSize: 17; font.weight: Font.Bold }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 13
            text: Theme.tr("When a word from this list appears in your text it is replaced with the correct one. The case is kept: ПИРВЕТ → ПРИВЕТ, Пирвет → Привет, пирвет → привет.")
        }

        // --- add row
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Field {
                id: wrongField
                Layout.fillWidth: true; Layout.preferredWidth: 1
                placeholderText: Theme.tr("Typo")
                onAccepted: rightField.forceActiveFocus()
            }
            Text { text: "→"; color: Theme.subtext; font.pixelSize: 18 }
            Field {
                id: rightField
                Layout.fillWidth: true; Layout.preferredWidth: 1
                placeholderText: Theme.tr("Correct word")
                onAccepted: root.addRule()
            }
            SmallButton { implicitHeight: 38; label: Theme.tr("Add"); fill: Theme.accent; labelColor: "white"; onClicked: root.addRule() }
        }
        Text {
            Layout.fillWidth: true
            visible: root.status !== ""
            text: root.status
            wrapMode: Text.WordWrap
            color: root.statusError ? Theme.danger : Theme.success
            font.pixelSize: 13
        }

        // --- filter + counter + bulk
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Field {
                id: filterField
                Layout.fillWidth: true
                implicitHeight: 34
                placeholderText: Theme.tr("Search the list…")
                onTextChanged: backend.setCorrectionFilter(text)
            }
            Text {
                color: Theme.subtext; font.pixelSize: 13
                text: backend.correctionsInfo.shown === backend.correctionsInfo.total
                      ? Theme.tr("Rules: {n}").replace("{n}", backend.correctionsInfo.total)
                      : Theme.tr("Showing {a} of {n}").replace("{a}", backend.correctionsInfo.shown).replace("{n}", backend.correctionsInfo.total)
            }
            SmallButton { label: Theme.tr("Add many"); onClicked: { bulk.result = ""; bulk.open(); bulkText.forceActiveFocus() } }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }

        // --- list (wrapped, so the empty-state hint can be centered over the whole area)
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        ListView {
            id: list
            anchors.fill: parent
            clip: true
            spacing: 6
            boundsBehavior: Flickable.StopAtBounds
            model: backend.correctionsModel
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: RowLayout {
                id: row
                width: ListView.view.width - 14
                height: 38
                spacing: 8
                Field {
                    id: wf
                    Layout.fillWidth: true; Layout.preferredWidth: 1
                    text: model.wrong
                    onEditingFinished: root.saveRow(model.realIndex, wf, rf, model.wrong, model.right)
                }
                Text { text: "→"; color: Theme.subtext; font.pixelSize: 18 }
                Field {
                    id: rf
                    Layout.fillWidth: true; Layout.preferredWidth: 1
                    text: model.right
                    onEditingFinished: root.saveRow(model.realIndex, wf, rf, model.wrong, model.right)
                }
                Rectangle {
                    Layout.preferredWidth: 34; Layout.preferredHeight: 34
                    radius: 17
                    color: dma.containsMouse ? Theme.danger : "transparent"
                    Text { anchors.centerIn: parent; text: "✕"; font.pixelSize: 14; color: dma.containsMouse ? "white" : Theme.subtext }
                    MouseArea {
                        id: dma
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: backend.removeCorrection(model.realIndex)
                    }
                }
            }
        }
            Text {
                anchors.centerIn: parent
                width: parent.width - 40
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                visible: list.count === 0
                color: Theme.subtext; font.pixelSize: 14
                text: filterField.text === "" ? Theme.tr("No rules yet. Example: пирвет → привет") : ""
            }
        }
    }

    // --- bulk import popup
    Popup {
        id: bulk
        property string result: ""
        modal: true
        parent: Overlay.overlay
        anchors.centerIn: Overlay.overlay
        width: Math.min(520, Overlay.overlay ? Overlay.overlay.width - 40 : 520)
        height: 380
        padding: 14
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { radius: 12; color: Theme.panel; border.color: Theme.divider }
        contentItem: ColumnLayout {
            spacing: 8
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.text; font.pixelSize: 13
                text: Theme.tr("One rule per line:  typo = right   (or  typo -> right)")
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                TextArea {
                    id: bulkText
                    wrapMode: TextArea.Wrap
                    color: Theme.text; font.pixelSize: 14
                    placeholderText: "пирвет = привет\nщас -> сейчас\nтоесть → то есть"
                    placeholderTextColor: Theme.subtext
                    selectByMouse: true
                    background: Rectangle { radius: 8; color: Theme.panelAlt }
                }
            }
            Text {
                Layout.fillWidth: true
                visible: bulk.result !== ""
                text: bulk.result
                wrapMode: Text.WordWrap
                color: Theme.subtext; font.pixelSize: 12
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                SmallButton { label: Theme.tr("Close"); onClicked: bulk.close() }
                SmallButton {
                    label: Theme.tr("Add"); fill: Theme.accent; labelColor: "white"
                    onClicked: { bulk.result = backend.addCorrectionsBulk(bulkText.text) }
                }
            }
        }
    }
}
