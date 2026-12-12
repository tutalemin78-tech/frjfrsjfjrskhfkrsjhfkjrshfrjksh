import QtQuick
import QtQuick.Controls
import "."

// Compact pill button used in the settings dialog.
Rectangle {
    id: root
    property string label: ""
    property color fill: Theme.panelAlt
    property color labelColor: Theme.text
    signal clicked()
    implicitHeight: 32
    implicitWidth: lbl.implicitWidth + 24
    radius: height / 2
    color: ma.containsMouse ? Qt.lighter(fill, 1.08) : fill
    scale: ma.pressed ? 0.95 : 1
    Behavior on scale { NumberAnimation { duration: 80 } }
    Text {
        id: lbl
        anchors.centerIn: parent
        text: root.label
        color: root.labelColor
        font.pixelSize: 13
        font.weight: Font.Medium
    }
    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}
