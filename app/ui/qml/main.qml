import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ApplicationWindow {
    id: win
    visible: true
    width: 1280
    height: 820
    minimumWidth: 760
    minimumHeight: 520
    title: "Combogram"
    color: Theme.panel

    // theme + language are pushed into the Theme singleton
    Binding { target: Theme; property: "dark"; value: backend.ui.darkTheme }
    Binding { target: Theme; property: "dict"; value: backend.dictionary }

    palette.window: Theme.panel
    palette.windowText: Theme.text
    palette.text: Theme.text
    palette.base: Theme.panel
    palette.button: Theme.panelAlt
    palette.buttonText: Theme.text
    palette.highlight: Theme.accent
    palette.highlightedText: "white"
    palette.midlight: Theme.hover
    palette.mid: Theme.divider
    palette.dark: Theme.accent
    palette.light: Theme.panel
    palette.placeholderText: Theme.subtext

    readonly property string screen: backend.ui.screen
    readonly property real sidebarWidth: Math.max(Theme.sidebarMin, Math.min(430, width * 0.3))

    // ------------------------------------------------ screens
    SetupPage {
        anchors.fill: parent
        visible: opacity > 0.01
        opacity: win.screen === "setup" ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 200 } }
    }
    LoginPage {
        anchors.fill: parent
        visible: opacity > 0.01
        opacity: win.screen === "login" ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 200 } }
    }

    Item {
        id: mainView
        anchors.fill: parent
        visible: opacity > 0.01
        opacity: win.screen === "main" ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 200 } }
        transform: Scale { id: mainScale; origin.x: mainView.width / 2; origin.y: mainView.height / 2; xScale: 1; yScale: 1 }
        ParallelAnimation {
            id: accountAnim
            NumberAnimation { target: mainView; property: "opacity"; from: 0.35; to: 1; duration: 260 }
            NumberAnimation { target: mainScale; property: "xScale"; from: 0.985; to: 1; duration: 300; easing.type: Easing.OutCubic }
            NumberAnimation { target: mainScale; property: "yScale"; from: 0.985; to: 1; duration: 300; easing.type: Easing.OutCubic }
        }

        FloodBanner {
            id: flood
            anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
        }

        Sidebar {
            id: sidebar
            anchors.top: flood.bottom; anchors.bottom: parent.bottom; anchors.left: parent.left
            width: win.sidebarWidth
            onMenuRequested: drawer.open()
        }
        Rectangle {
            id: splitter
            anchors.top: flood.bottom; anchors.bottom: parent.bottom; anchors.left: sidebar.right
            width: 1; color: Theme.divider
        }
        ChatView {
            id: chatView
            anchors.top: flood.bottom; anchors.bottom: parent.bottom
            anchors.left: splitter.right; anchors.right: parent.right
        }
    }

    AccountDrawer { id: drawer }
    Toast { id: toast; z: 100 }
    SettingsDialog { id: settingsDialog }
    PhotoViewer { id: photoViewer }

    // ------------------------------------------------ backend signals
    Connections {
        target: backend
        function onToast(text) { toast.show(text) }
        function onFloodShake() { flood.shake() }
        function onAccountSwitched() { accountAnim.restart() }
        function onSettingsRequested(tab) { settingsDialog.openTab(tab) }
        function onPhotoRequested(url, name) { photoViewer.show(url, name) }
    }

    // ------------------------------------------------ shortcuts
    Shortcut { sequence: "Ctrl+K"; onActivated: sidebar.focusSearch() }
    Shortcut { sequence: "Ctrl+F"; onActivated: chatView.openSearch() }
    Shortcut { sequence: "Ctrl+1"; onActivated: backend.switchAccount(1) }
    Shortcut { sequence: "Ctrl+2"; onActivated: backend.switchAccount(2) }
    Shortcut { sequence: "Ctrl+3"; onActivated: backend.switchAccount(3) }
    Shortcut { sequence: "Ctrl+,"; onActivated: backend.openSettings(0) }
    Shortcut {
        sequence: "F1"
        enabled: win.screen === "main" && backend.ui.chatOpen
        onActivated: backend.toggleAutotyper()
    }
    Shortcut {
        sequence: "Escape"
        enabled: win.screen === "main" && !chatView.popupOpen && !drawer.opened && !sidebar.searchFocused
                 && !settingsDialog.opened && !photoViewer.opened
        onActivated: {
            if (backend.ui.chatSearchOpen) chatView.closeSearch()
            else if (!chatView.inputFocused) {
                backend.stopAll()
                toast.show(Theme.tr("Stopped: typing and queues cleared"))
            }
        }
    }
}
