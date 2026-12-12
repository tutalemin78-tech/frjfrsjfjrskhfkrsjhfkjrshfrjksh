import QtQuick
import QtMultimedia
import "."

// Voice message player (loaded lazily by MessageBubble, so a missing QtMultimedia only affects voice notes).
Item {
    id: row
    property int msgId: 0
    property int duration: 0
    property bool out: false
    property string url: ""
    height: 40

    function fmt(sec) {
        sec = Math.max(0, Math.round(sec))
        var m = Math.floor(sec / 60), s = sec % 60
        return m + ":" + (s < 10 ? "0" : "") + s
    }

    MediaPlayer {
        id: player
        audioOutput: AudioOutput {}
    }
    Connections {
        target: backend
        function onVoiceReady(id, u) {
            if (id === row.msgId) {
                row.url = u
                player.source = u
                player.play()
            }
        }
    }
    Rectangle {
        id: btn
        width: 38; height: 38; radius: 19
        color: Theme.accent
        anchors.verticalCenter: parent.verticalCenter
        scale: bma.pressed ? 0.9 : 1
        Behavior on scale { NumberAnimation { duration: 90 } }
        Text {
            anchors.centerIn: parent
            text: player.playbackState === MediaPlayer.PlayingState ? "❚❚" : "▶"
            color: "white"; font.pixelSize: 15
        }
        MouseArea {
            id: bma
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                if (player.playbackState === MediaPlayer.PlayingState) player.pause()
                else if (row.url === "") backend.requestVoice(row.msgId)
                else player.play()
            }
        }
    }
    Column {
        anchors.left: btn.right; anchors.leftMargin: 10; anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: 5
        Rectangle {
            width: parent.width; height: 4; radius: 2
            color: Theme.bubbleMeta; opacity: 0.35
            Rectangle {
                height: parent.height; radius: 2; color: Theme.accent
                width: player.duration > 0 ? parent.width * player.position / player.duration : 0
            }
        }
        Text {
            text: player.playbackState === MediaPlayer.PlayingState ? row.fmt(player.position / 1000) : row.fmt(row.duration)
            color: Theme.bubbleMeta; font.pixelSize: 12
        }
    }
}
