import QtQuick
import QtQuick.Controls
import "."

Item {
    id: root
    property string icon: ""
    property int size: 40
    property real iconSize: 20
    property color iconColor: Theme.subtext
    property bool active: false
    property string tip: ""
    property int badge: 0
    signal clicked()
    width: size
    height: size

    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: Theme.hover
        opacity: ma.containsMouse ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
    }
    Rectangle {
        id: ripple
        anchors.centerIn: parent
        width: parent.width; height: width; radius: width / 2
        color: Theme.accent
        opacity: 0; scale: 0
        ParallelAnimation {
            id: rippleAnim
            NumberAnimation { target: ripple; property: "scale"; from: 0.2; to: 1; duration: 300; easing.type: Easing.OutCubic }
            SequentialAnimation {
                NumberAnimation { target: ripple; property: "opacity"; to: 0.22; duration: 80 }
                NumberAnimation { target: ripple; property: "opacity"; to: 0; duration: 260 }
            }
        }
    }
    Text {
        anchors.centerIn: parent
        text: root.icon
        font.pixelSize: root.iconSize
        color: root.active ? Theme.accent : root.iconColor
        scale: ma.pressed ? 0.88 : 1
        Behavior on scale { NumberAnimation { duration: 90 } }
    }
    Rectangle {
        visible: root.badge > 0
        anchors.right: parent.right; anchors.top: parent.top
        height: 16; width: Math.max(16, badgeText.width + 8); radius: 8
        color: Theme.danger
        Text { id: badgeText; anchors.centerIn: parent; text: root.badge; color: "white"; font.pixelSize: 10; font.bold: true }
    }
    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onPressed: rippleAnim.restart()
        onClicked: root.clicked()
    }
    ToolTip.visible: ma.containsMouse && root.tip !== ""
    ToolTip.text: root.tip
    ToolTip.delay: 600
}
