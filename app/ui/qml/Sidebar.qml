import QtQuick
import QtQuick.Controls
import "."

// Left panel: hamburger + search, chat list and search results.
Rectangle {
    id: root
    color: Theme.panel
    signal menuRequested()
    function focusSearch() { searchField.forceActiveFocus(); searchField.selectAll() }
    readonly property bool searching: searchField.text.trim() !== ""
    readonly property bool searchFocused: searchField.activeFocus

    Item {
        id: top
        anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
        height: 56
        IconButton {
            id: menuBtn
            icon: "☰"; size: 40; iconSize: 22
            anchors.left: parent.left; anchors.leftMargin: 8; anchors.verticalCenter: parent.verticalCenter
            badge: backend.ui.otherUnread
            onClicked: root.menuRequested()
        }
        Rectangle {
            id: searchBox
            anchors.left: menuBtn.right; anchors.right: parent.right
            anchors.leftMargin: 8; anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            height: 40; radius: 20
            color: searchField.activeFocus ? Theme.panel : Theme.panelAlt
            border.width: searchField.activeFocus ? 2 : 0
            border.color: Theme.accent
            Behavior on color { ColorAnimation { duration: Theme.fast } }
            Text { id: lens; text: ""; anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 15; opacity: 0.6 }
            TextField {
                id: searchField
                anchors.left: lens.right; anchors.right: clearBtn.left; anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 4
                placeholderText: Theme.tr("Search")
                placeholderTextColor: Theme.subtext
                color: Theme.text; font.pixelSize: 15
                background: null
                onTextChanged: backend.search(text)
                Keys.onEscapePressed: { text = ""; focus = false }
            }
            IconButton {
                id: clearBtn
                visible: root.searching
                icon: "✕"; size: 28; iconSize: 13
                anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter
                onClicked: { searchField.text = ""; searchField.focus = false }
            }
            Item { id: spacerRight; anchors.right: parent.right; width: root.searching ? 0 : 8 }
        }
    }
    Rectangle {
        id: connBar
        anchors.top: top.bottom; anchors.left: parent.left; anchors.right: parent.right
        height: backend.ui.connection === "connecting" ? 26 : 0
        clip: true
        color: Theme.panelAlt
        Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        Text { anchors.centerIn: parent; text: Theme.tr("Connecting…"); color: Theme.subtext; font.pixelSize: 13 }
    }

    // Ping banner
    Rectangle {
        id: pingBar
        anchors.top: connBar.bottom; anchors.left: parent.left; anchors.right: parent.right
        height: backend.health.ping >= 0 ? 26 : 0
        clip: true
        color: Theme.panelAlt
        Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        Row {
            anchors.centerIn: parent
            spacing: 10
            Text {
                text: "" + Theme.tr("Ping") + " " + backend.health.ping.toFixed(0) + " " + Theme.tr("ms")
                      + " · " + Theme.tr("cycle") + " " + backend.health.comp.toFixed(1) + " " + Theme.tr("ms")
                color: backend.health.ping < 150 ? Theme.accent : "#ff6b6b"
                font.pixelSize: 11
            }
            Text {
                visible: !backend.health.crypto
                text: "cryptg"
                color: "#ff9800"
                font.pixelSize: 11
            }
        }
    }

    // Folder tabs
    Item {
        id: folderBar
        anchors.top: pingBar.bottom; anchors.left: parent.left; anchors.right: parent.right
        height: backend.folderTabs.length > 1 ? 42 : 0
        clip: true
        Behavior on height { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        ListView {
            id: folderList
            anchors.fill: parent
            orientation: ListView.Horizontal
            boundsBehavior: Flickable.StopAtBounds
            model: backend.folderTabs
            spacing: 0
            delegate: Item {
                required property var modelData
                width: Math.max(70, folderLabel.implicitWidth + 20)
                height: 42
                readonly property bool sel: modelData.id === backend.folderSel
                Rectangle {
                    anchors.bottom: parent.bottom; width: parent.width; height: 2
                    color: parent.sel ? Theme.accent : "transparent"
                    Behavior on color { ColorAnimation { duration: 150 } }
                }
                Column {
                    anchors.centerIn: parent; spacing: 0
                    Text {
                        id: folderLabel
                        text: (modelData.emoji ? modelData.emoji + " " : "") + modelData.title
                        color: parent.parent.sel ? Theme.accent : Theme.subtext
                        font.pixelSize: 13; font.weight: parent.parent.sel ? Font.Medium : Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        Behavior on color { ColorAnimation { duration: 150 } }
                    }
                    Rectangle {
                        visible: modelData.unread > 0
                        width: Math.max(18, unreadTxt.implicitWidth + 8); height: 16; radius: 8
                        color: Theme.unreadBadge
                        anchors.horizontalCenter: parent.horizontalCenter
                        Text {
                            id: unreadTxt; anchors.centerIn: parent
                            text: modelData.unread > 99 ? "99+" : modelData.unread
                            color: "white"; font.pixelSize: 10; font.weight: Font.Medium
                        }
                    }
                }
                MouseArea {
                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                    onClicked: backend.setFolder(modelData.id)
                }
            }
        }
    }

    // ------------------------------------------------------------ chats
    ListView {
        id: chats
        visible: !root.searching
        anchors.top: folderBar.bottom; anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right
        model: backend.chatModel
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 400
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        move: Transition { NumberAnimation { properties: "y"; duration: 220; easing.type: Easing.OutCubic } }
        displaced: Transition { NumberAnimation { properties: "y"; duration: 220; easing.type: Easing.OutCubic } }

        delegate: Item {
            id: row
            width: ListView.view.width
            height: 72
            readonly property bool sel: model.chatId === backend.ui.currentChatId

            Rectangle {
                anchors.fill: parent
                anchors.leftMargin: 6; anchors.rightMargin: 6; anchors.topMargin: 1; anchors.bottomMargin: 1
                radius: 10
                color: row.sel ? Theme.selected : (ma.containsMouse ? Theme.hover : "transparent")
                Behavior on color { ColorAnimation { duration: Theme.fast } }
                Ripple { id: rip; anchors.fill: parent; color: row.sel ? "white" : Theme.accent }
            }
            Avatar {
                id: av
                size: 54
                anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter
                source: model.avatar
                initials: model.initials
                bg: model.avatarColor
                Component.onCompleted: if (model.avatar === "") backend.requestAvatar(model.chatId)
            }
            Item {
                anchors.left: av.right; anchors.leftMargin: 12
                anchors.right: parent.right; anchors.rightMargin: 14
                anchors.verticalCenter: parent.verticalCenter
                height: 46
                Text {
                    id: titleText
                    anchors.left: parent.left; anchors.right: timeRow.left; anchors.rightMargin: 6
                    text: (model.kind === "group" ? "" : model.kind === "channel" ? "" : "") + model.title
                    color: row.sel ? "white" : Theme.text
                    font.pixelSize: 16; font.weight: Font.Medium
                    elide: Text.ElideRight
                }
                Row {
                    id: timeRow
                    anchors.right: parent.right
                    spacing: 4
                    Text {
                        visible: model.outStatus > 0
                        text: model.outStatus === 2 ? "✓✓" : (model.outStatus === 1 ? "✓" : "")
                        color: row.sel ? "white" : Theme.accent
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: model.timeText
                        color: row.sel ? "#e6f0fb" : Theme.subtext
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Text {
                    anchors.left: parent.left; anchors.right: badge.left; anchors.rightMargin: 6
                    anchors.bottom: parent.bottom
                    text: model.typing !== "" ? model.typing : model.lastText
                    color: model.typing !== "" ? (row.sel ? "white" : Theme.accent) : (row.sel ? "#e6f0fb" : Theme.subtext)
                    font.pixelSize: 14
                    elide: Text.ElideRight
                }
                Item {
                    id: badge
                    anchors.right: parent.right; anchors.bottom: parent.bottom
                    width: model.unread > 0 ? Math.max(22, cnt.width + 14) : (model.pinned ? 20 : 0)
                    height: 22
                    Rectangle {
                        visible: model.unread > 0
                        anchors.fill: parent; radius: 11
                        color: row.sel ? "white" : (model.muted ? Theme.mutedBadge : Theme.unreadBadge)
                        scale: model.unread > 0 ? 1 : 0
                        Behavior on scale { NumberAnimation { duration: 180; easing.type: Easing.OutBack } }
                        Text {
                            id: cnt
                            anchors.centerIn: parent
                            text: model.unread > 99 ? "99+" : model.unread
                            color: row.sel ? Theme.accent : "white"
                            font.pixelSize: 12; font.weight: Font.Medium
                        }
                    }
                    Text {
                        visible: model.unread === 0 && model.pinned
                        anchors.centerIn: parent
                        text: ""; font.pixelSize: 13; opacity: 0.6
                    }
                }
            }
            MouseArea {
                id: ma
                anchors.fill: parent
                hoverEnabled: true
                onPressed: (m) => rip.trigger(m.x, m.y)
                onClicked: backend.openChat(model.chatId)
            }
        }

        Text {
            anchors.centerIn: parent
            visible: chats.count === 0 && backend.ui.hasAccountsReady
            text: Theme.tr("Loading chats…")
            color: Theme.subtext; font.pixelSize: 15
        }
    }

    // ------------------------------------------------------------ search results
    ListView {
        id: results
        visible: root.searching
        anchors.top: folderBar.bottom; anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right
        model: backend.searchModel
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        delegate: Item {
            id: srow
            width: ListView.view.width
            height: model.kind === "header" ? 34 : 64
            Rectangle {
                visible: model.kind === "header"
                anchors.fill: parent; color: Theme.panelAlt
                Text {
                    anchors.left: parent.left; anchors.leftMargin: 16; anchors.verticalCenter: parent.verticalCenter
                    text: model.header; color: Theme.accent; font.pixelSize: 14; font.weight: Font.Medium
                }
            }
            Item {
                visible: model.kind !== "header"
                anchors.fill: parent
                Rectangle { anchors.fill: parent; color: sma.containsMouse ? Theme.hover : "transparent"; Ripple { id: srip; anchors.fill: parent } }
                Avatar {
                    id: sav
                    size: 44
                    anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter
                    source: model.avatar; initials: model.initials; bg: model.avatarColor
                    Component.onCompleted: if (model.kind !== "header" && model.avatar === "") backend.requestAvatar(model.chatId)
                }
                Column {
                    anchors.left: sav.right; anchors.leftMargin: 12; anchors.right: stime.left; anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2
                    Text { width: parent.width; text: model.title; color: Theme.text; font.pixelSize: 15; font.weight: Font.Medium; elide: Text.ElideRight }
                    Text { width: parent.width; text: model.subtitle; color: Theme.subtext; font.pixelSize: 13; elide: Text.ElideRight }
                }
                Text {
                    id: stime
                    anchors.right: parent.right; anchors.rightMargin: 14; anchors.top: parent.top; anchors.topMargin: 12
                    text: model.timeText; color: Theme.subtext; font.pixelSize: 12
                }
                MouseArea {
                    id: sma
                    anchors.fill: parent
                    hoverEnabled: true
                    onPressed: (m) => srip.trigger(m.x, m.y)
                    onClicked: {
                        var kind = model.kind, cid = model.chatId, mid = model.msgId
                        searchField.text = ""
                        searchField.focus = false
                        if (kind === "message") backend.openSearchMessage(cid, mid)
                        else backend.openPeer(cid)
                    }
                }
            }
        }
        Text {
            anchors.centerIn: parent
            visible: results.count === 0
            text: Theme.tr("Searching…")
            color: Theme.subtext; font.pixelSize: 15
        }
    }
}
