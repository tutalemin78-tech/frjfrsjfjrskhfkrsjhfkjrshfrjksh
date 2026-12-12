import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Hamburger menu: accounts (Ctrl+1/2/3), Add Account, Log out, Settings (tabs: Combo / Errors / Interface).
Drawer {
    id: root
    edge: Qt.LeftEdge
    width: 320
    height: parent ? parent.height : 600
    modal: true
    dim: true
    background: Rectangle { color: Theme.panel }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // header: active account
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 120
            color: Theme.dark ? "#1f2c3a" : Theme.accent
            Column {
                anchors.left: parent.left; anchors.leftMargin: 20; anchors.verticalCenter: parent.verticalCenter
                spacing: 6
                Text { text: "Combogram"; color: "white"; font.pixelSize: 20; font.weight: Font.Bold }
                Text { text: Theme.tr("Up to 3 accounts · Ctrl+1 / 2 / 3"); color: "#d8e8fa"; font.pixelSize: 12 }
            }
        }

        ListView {
            id: accounts
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(3, count) * 68
            model: backend.accountModel
            interactive: false
            delegate: Item {
                id: arow
                width: ListView.view.width; height: 68
                readonly property bool cur: model.slot === backend.ui.activeSlot
                Rectangle {
                    anchors.fill: parent
                    color: arow.cur ? Theme.hover : (ama.containsMouse ? Theme.hover : "transparent")
                    Ripple { id: arip; anchors.fill: parent }
                }
                Avatar {
                    id: aav; size: 46
                    anchors.left: parent.left; anchors.leftMargin: 18; anchors.verticalCenter: parent.verticalCenter
                    source: model.avatar; initials: model.initials; bg: model.avatarColor
                }
                Column {
                    anchors.left: aav.right; anchors.leftMargin: 12; anchors.right: abadge.left; anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    Text { width: parent.width; text: model.name !== "" ? model.name : Theme.tr("Account") + " " + model.slot; color: Theme.text; font.pixelSize: 15; font.weight: Font.Medium; elide: Text.ElideRight }
                    Text {
                        width: parent.width
                        text: model.state === "invalid" ? Theme.tr("Log in again") : (model.state === "loading" ? Theme.tr("Connecting…") : model.phone)
                        color: model.state === "invalid" ? Theme.danger : Theme.subtext; font.pixelSize: 13; elide: Text.ElideRight
                    }
                }
                Rectangle {
                    id: abadge
                    anchors.right: parent.right; anchors.rightMargin: 18; anchors.verticalCenter: parent.verticalCenter
                    visible: model.unread > 0 && !arow.cur
                    width: Math.max(22, atxt.width + 12); height: 22; radius: 11; color: Theme.unreadBadge
                    Text { id: atxt; anchors.centerIn: parent; text: model.unread; color: "white"; font.pixelSize: 12; font.weight: Font.Medium }
                }
                Text { visible: arow.cur; anchors.right: parent.right; anchors.rightMargin: 20; anchors.verticalCenter: parent.verticalCenter; text: "✓"; color: Theme.accent; font.pixelSize: 18 }
                MouseArea {
                    id: ama; anchors.fill: parent; hoverEnabled: true
                    onPressed: (m) => arip.trigger(m.x, m.y)
                    onClicked: { backend.switchAccount(model.slot); root.close() }
                }
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        MenuButton { label: "＋  " + Theme.tr("Add Account"); visible: accounts.count < 3; onClicked: { root.close(); backend.addAccount() } }
        MenuButton { label: "⎋  " + Theme.tr("Log out"); danger: true; onClicked: { root.close(); backend.logoutAccount(backend.ui.activeSlot) } }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }

        MenuButton { label: "⚙  " + Theme.tr("Settings"); onClicked: { root.close(); backend.openSettings(0) } }

        Item { Layout.fillHeight: true }
        Text {
            Layout.fillWidth: true
            Layout.margins: 16
            wrapMode: Text.WordWrap
            text: backend.ui.statsText
            color: Theme.subtext; font.pixelSize: 12
        }
    }

    component MenuButton: Item {
        id: mb
        property string label: ""
        property bool danger: false
        signal clicked()
        Layout.fillWidth: true
        Layout.preferredHeight: visible ? 48 : 0
        Rectangle { anchors.fill: parent; color: mma.containsMouse ? Theme.hover : "transparent"; Ripple { id: mrip; anchors.fill: parent } }
        Text { anchors.left: parent.left; anchors.leftMargin: 20; anchors.verticalCenter: parent.verticalCenter; text: mb.label; color: mb.danger ? Theme.danger : Theme.text; font.pixelSize: 15 }
        MouseArea { id: mma; anchors.fill: parent; hoverEnabled: true; onPressed: (m) => mrip.trigger(m.x, m.y); onClicked: mb.clicked() }
    }
}
