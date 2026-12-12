import QtQuick
import "."

// "Typing: ..." panel. The engine sends {text, startMs, durMs}; the number of visible characters is
// interpolated here on every frame, so the animation follows the exact WPM timeline.
Item {
    id: root
    readonly property var chunk: backend.typingChunk
    readonly property bool shown: chunk.active === true
    property real progress: 0
    property var chars: []
    readonly property int visibleCount: Math.round(progress * chars.length)

    visible: height > 0.5
    height: shown ? 40 : 0
    clip: true
    Behavior on height { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }

    function recompute() {
        if (!chunk.active || !(chunk.durMs > 0)) { progress = 0; return }
        var now = chunk.paused ? (chunk.pausedAt || backend.nowMs()) : backend.nowMs()
        progress = Math.max(0, Math.min(1, (now - chunk.startMs) / chunk.durMs))
    }
    onChunkChanged: { chars = Array.from(chunk.text || ""); recompute() }

    FrameAnimation {
        running: root.shown && !root.chunk.paused
        onTriggered: root.recompute()
    }

    Rectangle { anchors.fill: parent; color: Theme.panel }
    Rectangle { anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter; width: 3; height: 24; radius: 1.5; color: Theme.accent }
    Row {
        anchors.left: parent.left; anchors.leftMargin: 26
        anchors.right: counter.left; anchors.rightMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
        Text {
            id: label
            text: "✎ " + Theme.tr("Typing:")
            color: Theme.accent; font.pixelSize: 13; font.weight: Font.Medium
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            width: parent.width - label.width - 8
            anchors.verticalCenter: parent.verticalCenter
            text: root.chars.slice(0, root.visibleCount).join("") + (root.shown ? "▏" : "")
            color: Theme.text; font.pixelSize: 14
            elide: Text.ElideLeft
            maximumLineCount: 1
        }
    }
    Text {
        id: counter
        anchors.right: parent.right; anchors.rightMargin: 14; anchors.verticalCenter: parent.verticalCenter
        text: root.chunk.paused ? "" + Theme.tr("paused") : (root.chunk.total > 0 ? root.chunk.index + "/" + root.chunk.total : "")
        color: Theme.subtext; font.pixelSize: 12
    }
}
