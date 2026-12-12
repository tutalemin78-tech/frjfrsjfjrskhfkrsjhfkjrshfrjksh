import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// First launch: api_id / api_hash are not configured yet.
Rectangle {
    id: root
    color: Theme.panel

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(440, parent.width - 48)
        spacing: 14

        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            width: 110; height: 110; radius: 55
            color: Theme.accent
            Text { anchors.centerIn: parent; text: "✈"; color: "white"; font.pixelSize: 52 }
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            text: Theme.tr("Welcome to Combogram")
            color: Theme.text; font.pixelSize: 28; font.weight: Font.Bold
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 14
            text: Theme.tr("Enter your own api_id and api_hash. Get them at my.telegram.org → API development tools.")
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            text: "https://my.telegram.org/apps"
            color: Theme.accent; font.pixelSize: 14; font.underline: true
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Qt.openUrlExternally("https://my.telegram.org/apps") }
        }
        TextField {
            id: idField
            Layout.fillWidth: true; implicitHeight: 48
            placeholderText: "api_id"
            color: Theme.text; font.pixelSize: 15
            validator: RegularExpressionValidator { regularExpression: /[0-9]*/ }
            background: Rectangle { radius: 10; color: Theme.panel; border.width: idField.activeFocus ? 2 : 1; border.color: idField.activeFocus ? Theme.accent : Theme.divider }
        }
        TextField {
            id: hashField
            Layout.fillWidth: true; implicitHeight: 48
            placeholderText: "api_hash"
            color: Theme.text; font.pixelSize: 15
            background: Rectangle { radius: 10; color: Theme.panel; border.width: hashField.activeFocus ? 2 : 1; border.color: hashField.activeFocus ? Theme.accent : Theme.divider }
            Keys.onReturnPressed: save.clicked()
        }
        Text {
            Layout.fillWidth: true
            visible: backend.ui.apiError !== ""
            text: backend.ui.apiError
            color: Theme.danger; wrapMode: Text.WordWrap; font.pixelSize: 13
        }
        AccentButton {
            id: save
            Layout.fillWidth: true
            text: Theme.tr("Save and continue")
            onClicked: backend.submitApi(idField.text, hashField.text)
        }
    }
}
