import QtQuick
import "."

// Material-like ripple for rectangular areas; call trigger(x, y) on press.
Item {
    id: r
    property color color: Theme.accent
    property real maxOpacity: 0.18
    clip: true

    function trigger(px, py) {
        circle.x = px - circle.width / 2
        circle.y = py - circle.height / 2
        anim.restart()
    }

    Rectangle {
        id: circle
        width: Math.max(r.width, r.height) * 2.4
        height: width
        radius: width / 2
        color: r.color
        opacity: 0
        scale: 0
        ParallelAnimation {
            id: anim
            NumberAnimation { target: circle; property: "scale"; from: 0; to: 1; duration: 380; easing.type: Easing.OutCubic }
            SequentialAnimation {
                NumberAnimation { target: circle; property: "opacity"; to: r.maxOpacity; duration: 90 }
                NumberAnimation { target: circle; property: "opacity"; to: 0; duration: 300 }
            }
        }
    }
}
