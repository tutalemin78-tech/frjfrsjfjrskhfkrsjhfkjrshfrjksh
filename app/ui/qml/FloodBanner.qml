import QtQuick
import "."

// Red FloodWait banner with a live countdown. Enter during the countdown shakes it.
Item {
    id: root
    readonly property bool shown: backend.flood.active
    height: shown ? 46 : 0
    clip: false
    z: 50
    Behavior on height { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

    function shake() { shakeAnim.restart() }

    Rectangle {
        id: bar
        width: parent.width
        height: 46
        color: Theme.danger
        opacity: root.shown ? 1 : 0
        transform: [
            Translate { id: shakeT; x: 0 },
            Translate { y: root.shown ? 0 : -46; Behavior on y { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } } }
        ]
        Behavior on opacity { NumberAnimation { duration: 180 } }

        Row {
            anchors.centerIn: parent
            spacing: 10
            Text { text: ""; color: "white"; font.pixelSize: 20; anchors.verticalCenter: parent.verticalCenter }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                color: "white"
                font.pixelSize: 15
                font.weight: Font.Medium
                text: Theme.tr("FloodWait: you cannot write for {n} more sec").replace("{n}", backend.flood.remaining)
            }
        }
        Rectangle {
            anchors.bottom: parent.bottom
            height: 3
            width: backend.flood.total > 0 ? parent.width * Math.min(1, backend.flood.remaining / backend.flood.total) : 0
            color: "#ffffff"
            opacity: 0.6
        }
    }
    SequentialAnimation {
        id: shakeAnim
        NumberAnimation { target: shakeT; property: "x"; to: -14; duration: 45 }
        NumberAnimation { target: shakeT; property: "x"; to: 14; duration: 70 }
        NumberAnimation { target: shakeT; property: "x"; to: -10; duration: 60 }
        NumberAnimation { target: shakeT; property: "x"; to: 10; duration: 60 }
        NumberAnimation { target: shakeT; property: "x"; to: -5; duration: 50 }
        NumberAnimation { target: shakeT; property: "x"; to: 0; duration: 50 }
    }
}
