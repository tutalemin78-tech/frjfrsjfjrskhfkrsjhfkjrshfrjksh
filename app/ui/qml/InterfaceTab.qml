import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// "Interface" tab: theme, language, notifications, sound.
Item {
    component Line: RowLayout {
        property string label: ""
        default property alias control: holder.data
        Layout.fillWidth: true
        Layout.preferredHeight: 46
        Text { text: label; color: Theme.text; font.pixelSize: 15; Layout.fillWidth: true }
        Item { id: holder; Layout.preferredWidth: 130; Layout.preferredHeight: 34 }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 2

        Line { label: Theme.tr("Dark theme"); Switch { anchors.right: parent.right; checked: backend.ui.darkTheme; onToggled: backend.setTheme(checked ? "dark" : "light") } }
        Line {
            label: Theme.tr("Language")
            ComboBox {
                anchors.right: parent.right; width: 130; height: 34
                model: ["English", "Русский"]
                currentIndex: backend.ui.language === "ru" ? 1 : 0
                onActivated: (i) => backend.setLanguage(i === 1 ? "ru" : "en")
            }
        }
        Line { label: Theme.tr("Notifications"); Switch { anchors.right: parent.right; checked: backend.ui.notifications; onToggled: backend.setOption("notifications", checked) } }
        Line { label: Theme.tr("Sound"); Switch { anchors.right: parent.right; checked: backend.ui.sound; onToggled: backend.setOption("sound", checked) } }
        Item { Layout.fillHeight: true }
    }
}
