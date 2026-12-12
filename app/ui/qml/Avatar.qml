import QtQuick
import "."

// The avatar file is already ROUND (baked once in the background, see core/avatar_round.py): a plain Image, no
// offscreen effects. Until it is ready the colored initials circle is shown.
Item {
    id: root
    property string source: ""
    property string initials: "?"
    property color bg: "#65aadd"
    property int size: 54
    property bool online: false
    width: size
    height: size

    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: root.bg
        visible: img.status !== Image.Ready
        Text {
            anchors.centerIn: parent
            text: root.initials
            color: "white"
            font.pixelSize: root.size * 0.38
            font.weight: Font.Medium
        }
    }
    Image {
        id: img
        anchors.fill: parent
        source: root.source
        asynchronous: true
        fillMode: Image.PreserveAspectFit
        sourceSize: Qt.size(root.size * 2, root.size * 2)
        visible: status === Image.Ready
        smooth: true
    }
    Rectangle {
        visible: root.online
        width: root.size * 0.26; height: width; radius: width / 2
        anchors.right: parent.right; anchors.bottom: parent.bottom
        color: Theme.success; border.color: Theme.panel; border.width: 2
    }
}
