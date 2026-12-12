import QtQuick
import QtQuick.Controls
import "."

Item {
    Column {
        anchors.fill: parent; anchors.margins: 16; spacing: 10
        Text { text: "Слова, которые не отправляются отдельно (по одному в строке)"; color: Theme.text; width: parent.width; wrapMode: Text.Wrap }
        ScrollView {
            width: parent.width; height: parent.height - 100
            TextArea { id: words; color: Theme.text; Component.onCompleted: text = backend.boundWords() }
        }
        Button { text: "Сохранить"; onClicked: backend.saveBoundWords(words.text) }
    }
}
