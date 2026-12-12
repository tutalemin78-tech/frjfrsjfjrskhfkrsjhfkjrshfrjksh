import QtQuick
import QtQuick.Controls
import "."

Button {
    id: root
    property color fill: Theme.accent
    property color labelColor: "white"
    property int radiusPx: 10
    implicitHeight: 46
    implicitWidth: Math.max(100, label.implicitWidth + 40)
    hoverEnabled: true
    scale: down ? 0.97 : 1
    Behavior on scale { NumberAnimation { duration: 90 } }
    onPressed: bg.rip.trigger(width / 2, height / 2)

    background: Rectangle {
        id: bg
        property alias rip: rip
        radius: root.radiusPx
        color: root.enabled ? (root.hovered ? Qt.lighter(root.fill, 1.08) : root.fill) : Theme.mutedBadge
        Behavior on color { ColorAnimation { duration: 120 } }
        Ripple { id: rip; anchors.fill: parent; color: "white"; maxOpacity: 0.3 }
    }
    contentItem: Text {
        id: label
        text: root.text
        color: root.labelColor
        font.pixelSize: 15
        font.weight: Font.Medium
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
