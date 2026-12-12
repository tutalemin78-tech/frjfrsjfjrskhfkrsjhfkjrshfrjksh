import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Settings window with tabs: Combo | Errors (typo auto-correction) | Interface.
// Opened with backend.openSettings(tab) (gear in the composer, hamburger menu, Ctrl+,).
Popup {
    id: root
    parent: Overlay.overlay
    anchors.centerIn: Overlay.overlay
    modal: true
    dim: true
    padding: 0
    width: Math.min(660, Overlay.overlay ? Overlay.overlay.width - 40 : 660)
    height: Math.min(700, Overlay.overlay ? Overlay.overlay.height - 40 : 700)
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    function openTab(i) {
        bar.currentIndex = (i >= 0 && i <= 6) ? i : 0
        open()
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 140 }
        NumberAnimation { property: "scale"; from: 0.96; to: 1; duration: 170; easing.type: Easing.OutCubic }
    }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 100 } }
    background: Rectangle { radius: 14; color: Theme.panel; border.color: Theme.divider }

    component Tab: TabButton {
        id: tb
        implicitHeight: 42
        contentItem: Text {
            text: tb.text
            color: tb.checked ? Theme.accent : Theme.subtext
            font.pixelSize: 14; font.weight: Font.Medium
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            color: tb.hovered ? Theme.hover : "transparent"
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 2; color: Theme.accent; visible: tb.checked }
        }
    }

    contentItem: ColumnLayout {
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            Layout.margins: 14
            Text { text: "" + Theme.tr("Settings"); color: Theme.text; font.pixelSize: 19; font.weight: Font.Bold; Layout.fillWidth: true }
            IconButton { icon: "✕"; size: 32; iconSize: 16; onClicked: root.close() }
        }
        TabBar {
            id: bar
            Layout.fillWidth: true
            background: Rectangle { color: Theme.panel }
            Tab { text: "" + Theme.tr("Combo") }
            Tab { text: "" + Theme.tr("Legit") }
            Tab { text: "✏ " + Theme.tr("Errors") }
            Tab { text: "" + Theme.tr("Interface") }
            Tab { text: "" + Theme.tr("Triggers") }
            Tab { text: "" + Theme.tr("AutoTyper") }
            Tab { text: "Слова" }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.divider }
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: bar.currentIndex
            ComboTab {}
            LegitTab {}
            CorrectionsTab {}
            InterfaceTab {}
            TriggersTab {}
            AutoTyperTab {}
            WordsTab {}
        }
    }
}
