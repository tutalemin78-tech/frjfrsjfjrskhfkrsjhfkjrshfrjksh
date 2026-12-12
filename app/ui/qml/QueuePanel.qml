import QtQuick
import QtQuick.Controls
import "."

// Combo queue: what is left to send, pause/resume, remove a message, clear, Stop.
Item {
    id: root
    property bool expanded: false
    readonly property bool shown: backend.queue.count > 0
    visible: height > 0.5
    clip: true
    height: shown ? 40 + (expanded ? Math.min(150, (backend.queue.groups ? backend.queue.groups.length : 0) * 30 + 6) : 0) : 0
    Behavior on height { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }

    component Pill: Rectangle {
        id: pill
        property string label: ""
        property color fill: Theme.panel
        property color labelColor: Theme.text
        signal clicked()
        height: 26; width: t.implicitWidth + 20; radius: 13
        color: pma.containsMouse ? Qt.lighter(fill, 1.06) : fill
        scale: pma.pressed ? 0.94 : 1
        Behavior on scale { NumberAnimation { duration: 80 } }
        Text { id: t; anchors.centerIn: parent; text: pill.label; color: pill.labelColor; font.pixelSize: 12; font.weight: Font.Medium }
        MouseArea { id: pma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pill.clicked() }
    }

    Rectangle { anchors.fill: parent; color: Theme.panelAlt }

    Item {
        id: head
        height: 40; width: parent.width
        Row {
            anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter
            spacing: 10
            Text {
                text: "" + Theme.tr("Queue") + ": " + backend.queue.count + " " + Theme.tr("chunks")
                color: Theme.text; font.pixelSize: 13; font.weight: Font.Medium
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Row {
            anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            Pill {
                visible: backend.queue.count > 0
                label: backend.queue.paused ? "▶ " + Theme.tr("Resume") : "" + Theme.tr("Pause")
                onClicked: backend.queue.paused ? backend.resumeQueue() : backend.pauseQueue()
            }
            Pill { visible: backend.queue.count > 0; label: Theme.tr("Clear"); onClicked: backend.clearQueue() }
            Pill { label: "■ " + Theme.tr("Stop"); fill: Theme.danger; labelColor: "white"; onClicked: backend.stopAll() }
            Pill { visible: backend.queue.count > 0; label: root.expanded ? "▴" : "▾"; onClicked: root.expanded = !root.expanded }
        }
    }
    ListView {
        anchors.top: head.bottom; anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.leftMargin: 14; anchors.rightMargin: 14
        visible: root.expanded
        clip: true
        model: root.expanded ? backend.queue.groups : []
        delegate: Item {
            required property var modelData
            width: ListView.view.width; height: 30
            Text {
                anchors.left: parent.left; anchors.right: info.left; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
                text: (modelData.media ? "" : "") + modelData.preview
                color: Theme.text; font.pixelSize: 13; elide: Text.ElideRight
            }
            Text {
                id: info
                anchors.right: del.left; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
                text: modelData.chunks + " / " + modelData.words + " " + Theme.tr("words")
                color: Theme.subtext; font.pixelSize: 12
            }
            IconButton {
                id: del
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                size: 26; iconSize: 12; icon: "✕"; tip: Theme.tr("Remove from queue")
                onClicked: backend.removeGroup(modelData.group_id)
            }
        }
    }
}
