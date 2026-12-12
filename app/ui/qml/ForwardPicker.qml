import QtQuick
import QtQuick.Controls
import "."

Popup {
    id: root
    property int msgId: 0
    function openFor(id) { msgId = id; open() }
    modal: true
    anchors.centerIn: Overlay.overlay
    width: 360
    height: Math.min(520, (Overlay.overlay ? Overlay.overlay.height : 600) - 80)
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 150 }
        NumberAnimation { property: "scale"; from: 0.94; to: 1; duration: 180; easing.type: Easing.OutCubic }
    }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 100 } }
    background: Rectangle { radius: 14; color: Theme.panel; border.color: Theme.divider }

    Text {
        id: title
        x: 18; y: 14
        text: Theme.tr("Forward to…")
        color: Theme.text; font.pixelSize: 18; font.weight: Font.Bold
    }
    ListView {
        anchors.top: title.bottom; anchors.topMargin: 10
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        clip: true
        model: backend.chatModel
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        delegate: Item {
            width: ListView.view.width; height: 58
            Rectangle { anchors.fill: parent; color: fma.containsMouse ? Theme.hover : "transparent" }
            Avatar {
                id: fav; size: 40
                anchors.left: parent.left; anchors.leftMargin: 16; anchors.verticalCenter: parent.verticalCenter
                source: model.avatar; initials: model.initials; bg: model.avatarColor
            }
            Text {
                anchors.left: fav.right; anchors.leftMargin: 12; anchors.right: parent.right; anchors.rightMargin: 16
                anchors.verticalCenter: parent.verticalCenter
                text: model.title; color: Theme.text; font.pixelSize: 15; elide: Text.ElideRight
            }
            MouseArea {
                id: fma; anchors.fill: parent; hoverEnabled: true
                onClicked: { backend.forwardMessage(root.msgId, model.chatId); root.close() }
            }
        }
    }
}
