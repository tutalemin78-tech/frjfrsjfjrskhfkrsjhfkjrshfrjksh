import QtQuick
import "."

Rectangle {
    id: root
    property alias text: label.text
    height: 40
    width: Math.min(parent ? parent.width - 40 : 400, label.implicitWidth + 40)
    radius: 20
    color: "#e6202b38"
    opacity: 0
    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
    y: parent ? parent.height - 120 : 0
    transform: Translate { id: tr; y: 20 }

    function show(t) {
        label.text = t
        hideTimer.restart()
        showAnim.restart()
    }

    Text {
        id: label
        anchors.centerIn: parent
        color: "white"
        font.pixelSize: 14
        width: Math.min(implicitWidth, root.parent ? root.parent.width - 80 : 360)
        elide: Text.ElideRight
    }
    ParallelAnimation {
        id: showAnim
        NumberAnimation { target: root; property: "opacity"; to: 1; duration: 160 }
        NumberAnimation { target: tr; property: "y"; to: 0; duration: 200; easing.type: Easing.OutCubic }
    }
    ParallelAnimation {
        id: hideAnim
        NumberAnimation { target: root; property: "opacity"; to: 0; duration: 220 }
        NumberAnimation { target: tr; property: "y"; to: 20; duration: 220 }
    }
    Timer { id: hideTimer; interval: 3200; onTriggered: hideAnim.restart() }
}
