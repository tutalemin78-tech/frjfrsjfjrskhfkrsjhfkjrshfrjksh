import QtQuick
import QtQuick.Controls
import "."

// One message delegate (list is BottomToTop: index 0 is the newest message).
Item {
    id: root
    required property var model
    required property int index
    signal menuRequested(int msgId, string text, bool outgoing, int replies)

    readonly property bool out: model.outgoing
    readonly property bool isSticker: model.mediaType === "sticker"
    readonly property bool isVisual: model.mediaType === "photo" || model.mediaType === "video"
    readonly property real maxBubble: Math.min(width * 0.78, 520)
    readonly property real innerMax: Math.max(120, maxBubble - 24)
    readonly property bool flash: model.msgId > 0 && backend.ui.highlightId === model.msgId
    readonly property real photoW: Math.min(innerMax, 340)
    readonly property real mediaBlockW: isVisual ? photoW
        : (model.mediaType === "voice" || model.mediaType === "file") ? 240
        : isSticker ? 170 : 0
    readonly property real contentW: Math.min(innerMax, Math.max(
        measure.contentWidth,
        model.showSender ? senderMeasure.width : 0,
        model.fwd !== "" ? fwdMeasure.width : 0,
        model.replyTo > 0 ? Math.min(260, Math.max(replyMeasure.width, replySenderMeasure.width) + 12) : 0,
        mediaBlockW,
        model.repliesCount > 0 ? 130 : 0,
        96))

    function fmtSize(b) {
        if (b < 1024) return b + " B"
        if (b < 1048576) return (b / 1024).toFixed(1) + " KB"
        return (b / 1048576).toFixed(1) + " MB"
    }

    width: ListView.view ? ListView.view.width : 600
    height: col.height

    Component.onCompleted: {
        if ((isVisual || isSticker) && model.mediaPath === "" && model.msgId > 0)
            backend.ensureMedia(model.msgId)
    }

    // invisible measuring helpers
    Text { id: measure; visible: false; width: root.innerMax; wrapMode: Text.Wrap; text: model.text; font.pixelSize: 15 }
    Text { id: senderMeasure; visible: false; text: model.sender; font.pixelSize: 14; font.weight: Font.Medium }
    Text { id: fwdMeasure; visible: false; text: Theme.tr("Forwarded from") + " " + model.fwd; font.pixelSize: 13 }
    Text { id: replyMeasure; visible: false; text: model.replyText; font.pixelSize: 13 }
    Text { id: replySenderMeasure; visible: false; text: model.replySender; font.pixelSize: 13; font.weight: Font.Medium }

    HoverHandler { id: hh }
    TapHandler {
        acceptedButtons: Qt.RightButton
        onTapped: if (!model.service) root.menuRequested(model.msgId, model.text, root.out, model.repliesCount)
    }
    TapHandler {
        acceptedButtons: Qt.LeftButton
        onDoubleTapped: if (!model.service && model.msgId > 0) backend.replyTo(model.msgId)
    }

    // highlight band when jumping to a message
    Rectangle {
        anchors.fill: parent
        color: Theme.accent
        opacity: root.flash ? 0.28 : 0
        Behavior on opacity { NumberAnimation { duration: 420 } }
    }

    Column {
        id: col
        width: parent.width

        // ---- service message
        Item {
            width: parent.width
            height: model.service ? 34 : 0
            visible: model.service
            Rectangle {
                anchors.centerIn: parent
                height: 24; width: Math.min(parent.width - 40, svcText.implicitWidth + 24); radius: 12
                color: Theme.chip
                Text { id: svcText; anchors.centerIn: parent; width: parent.width - 16; horizontalAlignment: Text.AlignHCenter; text: model.text; color: "white"; font.pixelSize: 13; elide: Text.ElideRight }
            }
        }

        // ---- regular message
        Item {
            id: rowItem
            width: parent.width
            visible: !model.service
            height: model.service ? 0 : bubble.height + (model.showSender ? 6 : 3)

            Rectangle {
                id: bubble
                x: root.out ? root.width - width - 14 : 14
                y: model.showSender ? 4 : 1
                width: root.contentW + 24
                height: inner.height + 14
                radius: 15
                color: root.isSticker ? "transparent" : (root.out ? Theme.bubbleOut : Theme.bubbleIn)
                opacity: model.isLocal && model.status === 0 ? 0.88 : 1
                transformOrigin: root.out ? Item.BottomRight : Item.BottomLeft

                Column {
                    id: inner
                    x: 12; y: 7
                    width: root.contentW
                    spacing: 4

                    Text {
                        visible: model.showSender
                        width: parent.width
                        text: model.sender
                        color: model.senderColor
                        font.pixelSize: 14; font.weight: Font.Medium
                        elide: Text.ElideRight
                    }
                    Text {
                        visible: model.fwd !== ""
                        width: parent.width
                        text: Theme.tr("Forwarded from") + " " + model.fwd
                        color: Theme.accent; font.pixelSize: 13; font.italic: true
                        elide: Text.ElideRight
                    }
                    // reply quote
                    Item {
                        visible: model.replyTo > 0
                        width: parent.width
                        height: visible ? 38 : 0
                        Rectangle { x: 0; width: 3; height: parent.height; radius: 1.5; color: Theme.accent }
                        Column {
                            x: 10; width: parent.width - 10; anchors.verticalCenter: parent.verticalCenter
                            Text { width: parent.width; text: model.replySender; color: Theme.accent; font.pixelSize: 13; font.weight: Font.Medium; elide: Text.ElideRight }
                            Text { width: parent.width; text: model.replyText; color: root.out ? Theme.text : Theme.subtext; font.pixelSize: 13; elide: Text.ElideRight }
                        }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.jumpTo(model.replyTo) }
                    }
                    // photo / video
                    Item {
                        visible: root.isVisual
                        width: parent.width
                        height: visible ? Math.max(90, Math.min(420, model.mediaW > 0 ? width * model.mediaH / model.mediaW : width * 0.75)) : 0
                        Rectangle { anchors.fill: parent; radius: 8; color: "#22000000"; visible: pimg.status !== Image.Ready
                            BusyIndicator { anchors.centerIn: parent; running: parent.visible; width: 32; height: 32 } }
                        Image {
                            id: pimg
                            anchors.fill: parent
                            source: model.mediaPath
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            sourceSize.width: 720
                        }
                        // click: photo -> full-size viewer, video -> system player
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: model.mediaType === "photo" ? backend.openPhoto(model.msgId) : backend.openFile(model.msgId)
                        }
                        Rectangle {
                            visible: model.mediaType === "video"
                            anchors.centerIn: parent; width: 52; height: 52; radius: 26; color: "#99000000"
                            Text { anchors.centerIn: parent; text: "▶"; color: "white"; font.pixelSize: 22 }
                        }
                        Rectangle {
                            visible: model.isLocal && model.status === 0
                            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                            height: 4; color: "#55000000"
                            Rectangle { height: parent.height; width: parent.width * model.progress; color: Theme.accent }
                        }
                    }
                    // sticker
                    Image {
                        visible: root.isSticker
                        width: 170; height: visible ? 170 : 0
                        source: model.mediaPath
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        sourceSize: Qt.size(340, 340)
                    }
                    // voice message
                    Loader {
                        active: model.mediaType === "voice"
                        visible: active
                        width: parent.width
                        height: active ? 40 : 0
                        source: "VoiceRow.qml"
                        onLoaded: { item.msgId = model.msgId; item.duration = model.mediaDuration; item.out = root.out }
                    }
                    // file
                    Item {
                        visible: model.mediaType === "file"
                        width: parent.width
                        height: visible ? 46 : 0
                        Rectangle {
                            id: fileIcon
                            width: 44; height: 44; radius: 22; color: Theme.accent
                            Text { anchors.centerIn: parent; text: ""; font.pixelSize: 20 }
                        }
                        Column {
                            anchors.left: fileIcon.right; anchors.leftMargin: 10; anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            Text { width: parent.width; text: model.mediaName; color: Theme.bubbleText; font.pixelSize: 14; font.weight: Font.Medium; elide: Text.ElideMiddle }
                            Text { text: root.fmtSize(model.mediaSize); color: Theme.bubbleMeta; font.pixelSize: 12 }
                        }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.openFile(model.msgId) }
                    }
                    // text
                    Text {
                        visible: model.text !== "" && !root.isSticker || (model.text !== "" && root.isSticker)
                        width: parent.width
                        text: model.html
                        textFormat: Text.RichText
                        wrapMode: Text.Wrap
                        color: Theme.bubbleText
                        linkColor: Theme.accent
                        font.pixelSize: 15
                        lineHeight: 1.08
                        onLinkActivated: (link) => Qt.openUrlExternally(link)
                        HoverHandler { cursorShape: parent.hoveredLink !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
                    }
                    // reactions
                    Flow {
                        visible: model.reactions.length > 0
                        width: parent.width
                        spacing: 6
                        Repeater {
                            model: root.model.reactions
                            delegate: Rectangle {
                                required property var modelData
                                height: 24; width: rtxt.width + 16; radius: 12
                                color: modelData.chosen ? Theme.accent : Qt.rgba(0.2, 0.56, 0.93, 0.18)
                                Text {
                                    id: rtxt; anchors.centerIn: parent
                                    text: modelData.emoji + " " + modelData.count
                                    color: modelData.chosen ? "white" : Theme.bubbleText
                                    font.pixelSize: 13
                                }
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.react(root.model.msgId, modelData.emoji) }
                            }
                        }
                    }
                    // replies chip -> thread
                    Item {
                        visible: model.repliesCount > 0 && !backend.ui.inThread
                        width: parent.width
                        height: visible ? 28 : 0
                        Rectangle {
                            anchors.fill: parent; radius: 8
                            color: chipMa.containsMouse ? Qt.rgba(0.2, 0.56, 0.93, 0.25) : Qt.rgba(0.2, 0.56, 0.93, 0.13)
                            Behavior on color { ColorAnimation { duration: 100 } }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter; anchors.left: parent.left; anchors.leftMargin: 10
                                text: "" + model.repliesCount + " " + (model.repliesCount === 1 ? Theme.tr("reply") : Theme.tr("replies"))
                                color: Theme.accent; font.pixelSize: 13; font.weight: Font.Medium
                            }
                            Text { anchors.verticalCenter: parent.verticalCenter; anchors.right: parent.right; anchors.rightMargin: 10; text: "›"; color: Theme.accent; font.pixelSize: 16 }
                            MouseArea { id: chipMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: backend.openThread(model.msgId) }
                        }
                    }
                    // time + ticks
                    Item {
                        width: parent.width
                        height: 15
                        Row {
                            anchors.right: parent.right
                            spacing: 4
                            Text { visible: model.edited; text: Theme.tr("edited"); color: Theme.bubbleMeta; font.pixelSize: 11 }
                            Text { text: model.timeText; color: Theme.bubbleMeta; font.pixelSize: 11 }
                            Text {
                                visible: root.out
                                text: model.status === 3 ? "❗" : (model.status === 2 ? "✓✓" : (model.status === 1 ? "✓" : ""))
                                color: model.status === 3 ? Theme.danger : (model.status === 2 ? Theme.accent : Theme.bubbleMeta)
                                font.pixelSize: 11; font.weight: Font.Bold
                            }
                        }
                    }
                }
                // flash overlay
                Rectangle {
                    anchors.fill: parent; radius: parent.radius; color: "white"
                    opacity: root.flash ? 0.35 : 0
                    visible: !root.isSticker
                    Behavior on opacity { NumberAnimation { duration: 420 } }
                }
            }

            // floating "Reply" button next to the bubble
            Rectangle {
                id: replyBtn
                width: 34; height: 34; radius: 17
                color: Theme.chip
                x: root.out ? bubble.x - width - 8 : bubble.x + bubble.width + 8
                y: bubble.y + bubble.height - height
                opacity: hh.hovered && model.msgId > 0 ? 1 : 0
                visible: opacity > 0.01
                scale: rma.pressed ? 0.9 : (opacity > 0.5 ? 1 : 0.8)
                Behavior on opacity { NumberAnimation { duration: 140 } }
                Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutBack } }
                Text { anchors.centerIn: parent; text: "↩"; color: "white"; font.pixelSize: 18 }
                MouseArea { id: rma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: backend.replyTo(model.msgId) }
                ToolTip.visible: rma.containsMouse
                ToolTip.text: Theme.tr("Reply")
                ToolTip.delay: 400
            }
        }
    }
}
