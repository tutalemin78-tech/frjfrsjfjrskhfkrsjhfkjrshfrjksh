import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Right panel: header, (in-chat search), messages on the gradient wallpaper, composer.
Item {
    id: root
    readonly property bool inputFocused: composer.inputFocused
    readonly property bool popupOpen: composer.popupOpen || ctxMenu.visible || chatMenu.visible || fwd.visible
    property bool wasAtBottom: true

    function openSearch() {
        if (!backend.ui.chatOpen) return
        backend.setChatSearchOpen(true)
        searchInput.forceActiveFocus()
    }
    function closeSearch() { backend.setChatSearchOpen(false); searchInput.text = "" }

    // ---- wallpaper
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.wallTop }
            GradientStop { position: 1.0; color: Theme.wallBottom }
        }
    }
    Rectangle {
        visible: !backend.ui.chatOpen
        anchors.centerIn: parent
        height: 34; width: emptyText.width + 32; radius: 17
        color: Theme.chip
        Text { id: emptyText; anchors.centerIn: parent; text: Theme.tr("Select a chat to start messaging"); color: "white"; font.pixelSize: 14; font.weight: Font.Medium }
    }

    Item {
        id: content
        anchors.fill: parent
        visible: backend.ui.chatOpen
        transform: Translate { id: slideT; x: 0 }
        ParallelAnimation {
            id: switchAnim
            NumberAnimation { target: content; property: "opacity"; from: 0; to: 1; duration: 220 }
            NumberAnimation { target: slideT; property: "x"; from: 30; to: 0; duration: 280; easing.type: Easing.OutCubic }
        }

        // ------------------------------------------------ header
        Rectangle {
            id: header
            anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
            height: 58
            color: Theme.panel
            z: 5
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.divider }

            IconButton {
                id: backBtn
                visible: backend.ui.inThread
                icon: "←"; size: 40; iconSize: 22
                anchors.left: parent.left; anchors.leftMargin: 8; anchors.verticalCenter: parent.verticalCenter
                onClicked: backend.closeThread()
            }
            Avatar {
                id: hav
                visible: !backend.ui.inThread
                size: 42
                anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter
                source: backend.ui.currentAvatar
                initials: backend.ui.currentInitials
                bg: backend.ui.currentColor
            }
            Column {
                anchors.left: backend.ui.inThread ? backBtn.right : hav.right
                anchors.leftMargin: backend.ui.inThread ? 8 : 12
                anchors.right: hbuttons.left; anchors.rightMargin: 8
                anchors.verticalCenter: parent.verticalCenter
                spacing: 1
                Text {
                    width: parent.width
                    text: backend.ui.inThread ? Theme.tr("Thread") + " · " + backend.ui.threadCount + " " + (backend.ui.threadCount === 1 ? Theme.tr("reply") : Theme.tr("replies"))
                                              : backend.ui.currentTitle
                    color: Theme.text; font.pixelSize: 16; font.weight: Font.Medium; elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: backend.ui.inThread ? backend.ui.currentTitle
                        : (backend.ui.partnerTyping !== "" ? backend.ui.partnerTyping : backend.ui.currentSubtitle)
                    color: (!backend.ui.inThread && backend.ui.partnerTyping !== "") || backend.ui.currentSubtitle === Theme.tr("online") ? Theme.accent : Theme.subtext
                    font.pixelSize: 13; elide: Text.ElideRight
                }
            }
            Row {
                id: hbuttons
                anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                spacing: 2
                IconButton { icon: "⌕"; size: 40; iconSize: 18; tip: Theme.tr("Search in chat") + " (Ctrl+F)"; onClicked: root.openSearch() }
                IconButton { icon: "⋮"; size: 40; iconSize: 22; onClicked: chatMenu.popup() }
            }
            Menu {
                id: chatMenu
                MenuItem { text: Theme.tr("Search in chat"); onTriggered: root.openSearch() }
                MenuItem { text: Theme.tr("Clear Combo queue"); onTriggered: backend.clearQueue() }
                MenuItem { text: Theme.tr("Close chat"); onTriggered: backend.closeChat() }
            }
        }

        // ------------------------------------------------ in-chat search bar
        Rectangle {
            id: searchBar
            anchors.top: header.bottom; anchors.left: parent.left; anchors.right: parent.right
            height: backend.ui.chatSearchOpen ? 50 : 0
            visible: height > 0.5
            clip: true
            color: Theme.panel
            z: 4
            Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.divider }
            TextField {
                id: searchInput
                anchors.left: parent.left; anchors.leftMargin: 16
                anchors.right: counter.left; anchors.rightMargin: 8
                anchors.verticalCenter: parent.verticalCenter
                placeholderText: Theme.tr("Search messages…")
                placeholderTextColor: Theme.subtext
                color: Theme.text; font.pixelSize: 15
                background: null
                onTextChanged: searchDebounce.restart()
                Keys.onReturnPressed: backend.chatSearchStep(1)
                Keys.onEscapePressed: root.closeSearch()
                Timer { id: searchDebounce; interval: 350; onTriggered: backend.chatSearch(searchInput.text) }
            }
            Text {
                id: counter
                anchors.right: upBtn.left; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter
                text: backend.ui.chatSearchCount > 0 ? backend.ui.chatSearchIndex + " " + Theme.tr("of") + " " + backend.ui.chatSearchCount : ""
                color: Theme.subtext; font.pixelSize: 13
            }
            IconButton { id: upBtn; anchors.right: downBtn.left; anchors.verticalCenter: parent.verticalCenter; size: 34; iconSize: 14; icon: "▲"; onClicked: backend.chatSearchStep(1) }
            IconButton { id: downBtn; anchors.right: closeBtn.left; anchors.verticalCenter: parent.verticalCenter; size: 34; iconSize: 14; icon: "▼"; onClicked: backend.chatSearchStep(-1) }
            IconButton { id: closeBtn; anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; size: 34; iconSize: 14; icon: "✕"; onClicked: root.closeSearch() }
        }

        // ------------------------------------------------ messages
        ListView {
            id: list
            anchors.top: searchBar.bottom
            anchors.bottom: composer.top
            anchors.left: parent.left; anchors.right: parent.right
            clip: true
            verticalLayoutDirection: ListView.BottomToTop
            model: backend.ui.inThread ? backend.threadModel : backend.messageModel
            boundsBehavior: Flickable.StopAtBounds
            cacheBuffer: 800
            header: Item { height: 8 }
            footer: Item { height: 12 }
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            add: Transition {
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 200 }
                    NumberAnimation { property: "scale"; from: 0.9; to: 1; duration: 240; easing.type: Easing.OutBack }
                }
            }
            displaced: Transition { NumberAnimation { property: "y"; duration: 180; easing.type: Easing.OutCubic } }

            onAtYEndChanged: if (atYEnd && !backend.ui.inThread) backend.loadOlder()
            onAtYBeginningChanged: if (atYBeginning && backend.ui.hasNewer) backend.loadNewer()

            delegate: MessageBubble {
                onMenuRequested: (id, text, out, replies) => {
                    ctxMenu.msgId = id
                    ctxMenu.msgText = text
                    ctxMenu.msgOut = out
                    ctxMenu.msgReplies = replies
                    ctxMenu.popup()
                }
            }

            Connections {
                target: list.model
                function onRowsAboutToBeInserted(parent, first, last) { root.wasAtBottom = list.atYBeginning }
                function onRowsInserted(parent, first, last) {
                    if (first === 0 && root.wasAtBottom) list.positionViewAtBeginning()
                }
            }
        }
        BusyIndicator {
            running: backend.ui.loadingHistory
            visible: running
            width: 34; height: 34
            anchors.horizontalCenter: list.horizontalCenter
            anchors.top: list.top; anchors.topMargin: 8
        }

        // scroll-to-bottom button
        Rectangle {
            id: toBottom
            width: 42; height: 42; radius: 21
            color: Theme.panel
            border.color: Theme.divider
            anchors.right: parent.right; anchors.rightMargin: 16
            anchors.bottom: composer.top; anchors.bottomMargin: 14
            opacity: list.atYBeginning ? 0 : 1
            visible: opacity > 0.01
            scale: opacity > 0.5 ? 1 : 0.8
            Behavior on opacity { NumberAnimation { duration: 160 } }
            Behavior on scale { NumberAnimation { duration: 160; easing.type: Easing.OutBack } }
            Text { anchors.centerIn: parent; text: "↓"; color: Theme.accent; font.pixelSize: 20; font.weight: Font.Bold }
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { list.positionViewAtBeginning(); if (backend.ui.hasNewer) backend.loadNewer() } }
        }

        Composer {
            id: composer
            anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right
        }
    }

    // ---- drag & drop files
    DropArea {
        anchors.fill: parent
        enabled: backend.ui.chatOpen
        onDropped: (drop) => { if (drop.hasUrls) backend.addFiles(drop.urls) }
        Rectangle {
            anchors.fill: parent
            visible: parent.containsDrag
            color: "#aa1c6ed6"
            Text { anchors.centerIn: parent; text: " " + Theme.tr("Drop files to send"); color: "white"; font.pixelSize: 24; font.weight: Font.Bold }
        }
    }

    DebugOverlay {
        visible: backend.ui.debug && backend.ui.chatOpen
        anchors.right: parent.right; anchors.rightMargin: 14
        anchors.top: parent.top; anchors.topMargin: 76
        z: 20
    }

    // ---- message context menu
    Menu {
        id: ctxMenu
        property int msgId: 0
        property string msgText: ""
        property bool msgOut: false
        property int msgReplies: 0
        MenuItem { text: "↩  " + Theme.tr("Reply"); onTriggered: backend.replyTo(ctxMenu.msgId) }
        MenuItem { text: "⧉  " + Theme.tr("Copy Text"); enabled: ctxMenu.msgText !== ""; onTriggered: backend.copyText(ctxMenu.msgText) }
        MenuItem {
            text: "✎  " + Theme.tr("Edit")
            visible: ctxMenu.msgOut; height: visible ? implicitHeight : 0
            onTriggered: composer.beginEdit(ctxMenu.msgId)
        }
        MenuItem {
            text: " " + Theme.tr("Delete")
            visible: ctxMenu.msgOut; height: visible ? implicitHeight : 0
            onTriggered: backend.deleteMessage(ctxMenu.msgId)
        }
        MenuItem { text: "➦  " + Theme.tr("Forward"); onTriggered: fwd.openFor(ctxMenu.msgId) }
        MenuItem { text: " " + Theme.tr("Pin"); onTriggered: backend.pinMessage(ctxMenu.msgId) }
        Menu {
            title: "☺  " + Theme.tr("React")
            MenuItem { text: ""; onTriggered: backend.react(ctxMenu.msgId, "") }
            MenuItem { text: "❤"; onTriggered: backend.react(ctxMenu.msgId, "❤") }
            MenuItem { text: ""; onTriggered: backend.react(ctxMenu.msgId, "") }
            MenuItem { text: ""; onTriggered: backend.react(ctxMenu.msgId, "") }
            MenuItem { text: ""; onTriggered: backend.react(ctxMenu.msgId, "") }
            MenuItem { text: ""; onTriggered: backend.react(ctxMenu.msgId, "") }
        }
        MenuItem {
            text: " " + Theme.tr("View Replies") + " (" + ctxMenu.msgReplies + ")"
            visible: ctxMenu.msgReplies > 0 && !backend.ui.inThread
            height: visible ? implicitHeight : 0
            onTriggered: backend.openThread(ctxMenu.msgId)
        }
    }

    ForwardPicker { id: fwd }

    Connections {
        target: backend
        function onJumpRow(row) { list.positionViewAtIndex(row, ListView.Center) }
        function onScrollBottom() { list.positionViewAtBeginning() }
        function onChatOpened() { switchAnim.restart() }
        function onFocusInput() { composer.focusInput() }
    }
}
