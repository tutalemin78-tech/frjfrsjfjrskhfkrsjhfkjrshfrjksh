import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Typing speed control (30..600 WPM): a big editable number, a slider with a live value bubble above the handle,
// -/+ buttons (hold to repeat), quick values and the mouse wheel. Everything writes through backend.setCombo("wpm").
ColumnLayout {
    id: root
    property int value: backend.combo.wpm
    spacing: 6

    function setWpm(v) {
        var n = Math.round(Number(v))
        if (isNaN(n)) return
        backend.setCombo("wpm", Math.max(30, Math.min(600, n)))
    }

    // round -/+ button, repeats while it is held
    component Step: Rectangle {
        id: st
        property string label: ""
        property int delta: 1
        signal stepped(int d)
        implicitWidth: 40; implicitHeight: 40; radius: 20
        color: ma.pressed ? Theme.accent : Theme.panelAlt
        Text { anchors.centerIn: parent; text: st.label; color: ma.pressed ? "white" : Theme.text; font.pixelSize: 22; font.weight: Font.Bold }
        Timer { id: rep; interval: 330; repeat: true; onTriggered: { interval = 50; st.stepped(st.delta) } }
        MouseArea {
            id: ma
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onPressed: { st.stepped(st.delta); rep.interval = 330; rep.start() }
            onReleased: rep.stop()
            onCanceled: rep.stop()
        }
    }

    // ---- big readout: - [ 300 ] +
    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        Step { label: "−"; delta: -1; onStepped: (d) => root.setWpm(root.value + d) }
        Item {
            Layout.fillWidth: true
            implicitHeight: 48
            Row {
                anchors.centerIn: parent
                spacing: 8
                TextField {
                    id: field
                    width: 92; height: 46
                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    text: String(root.value)
                    color: Theme.accent; font.pixelSize: 32; font.weight: Font.Bold
                    selectByMouse: true
                    validator: IntValidator { bottom: 30; top: 600 }
                    inputMethodHints: Qt.ImhDigitsOnly
                    background: Rectangle { radius: 10; color: field.activeFocus ? Theme.panelAlt : "transparent"; border.width: field.activeFocus ? 2 : 0; border.color: Theme.accent }
                    onEditingFinished: { root.setWpm(text); text = String(root.value) }
                    onActiveFocusChanged: if (activeFocus) selectAll()
                }
                Text { text: "WPM"; color: Theme.subtext; font.pixelSize: 15; anchors.verticalCenter: parent.verticalCenter }
            }
        }
        Step { label: "+"; delta: 1; onStepped: (d) => root.setWpm(root.value + d) }
    }
    Connections { target: root; function onValueChanged() { if (!field.activeFocus) field.text = String(root.value) } }

    // ---- slider with a value bubble above the handle
    Slider {
        id: sl
        Layout.fillWidth: true
        Layout.topMargin: 30
        from: 30; to: 600; stepSize: 1
        snapMode: Slider.SnapAlways
        value: root.value
        onMoved: root.setWpm(value)
        background: Rectangle {
            x: sl.leftPadding; y: sl.topPadding + sl.availableHeight / 2 - height / 2
            width: sl.availableWidth; height: 6; radius: 3
            color: Theme.panelAlt
            Rectangle { width: sl.visualPosition * parent.width; height: parent.height; radius: 3; color: Theme.accent }
        }
        handle: Rectangle {
            x: sl.leftPadding + sl.visualPosition * (sl.availableWidth - width)
            y: sl.topPadding + sl.availableHeight / 2 - height / 2
            implicitWidth: 24; implicitHeight: 24; radius: 12
            color: "white"; border.color: Theme.accent; border.width: 3
            scale: sl.pressed ? 1.15 : 1
            Behavior on scale { NumberAnimation { duration: 90 } }
            Rectangle {
                visible: sl.pressed || sl.hovered
                width: bubbleText.implicitWidth + 20; height: 30; radius: 9
                color: Theme.accent
                anchors.horizontalCenter: parent.horizontalCenter
                y: -height - 8
                Text { id: bubbleText; anchors.centerIn: parent; text: Math.round(sl.value) + " WPM"; color: "white"; font.pixelSize: 14; font.weight: Font.Bold }
            }
        }
        WheelHandler { onWheel: (e) => root.setWpm(root.value + (e.angleDelta.y > 0 ? 5 : -5)) }
    }
    RowLayout {
        Layout.fillWidth: true
        Text { text: "30"; color: Theme.subtext; font.pixelSize: 12 }
        Item { Layout.fillWidth: true }
        Text {
            text: Theme.tr("≈ {n} words per second").replace("{n}", (root.value / 60).toFixed(1))
            color: Theme.subtext; font.pixelSize: 12
        }
        Item { Layout.fillWidth: true }
        Text { text: "600"; color: Theme.subtext; font.pixelSize: 12 }
    }

    // ---- quick values
    Flow {
        Layout.fillWidth: true
        Layout.preferredHeight: childrenRect.height
        spacing: 6
        Repeater {
            model: [100, 150, 200, 250, 300, 400, 500, 600]
            delegate: Rectangle {
                width: chipText.implicitWidth + 22; height: 28; radius: 14
                color: root.value === modelData ? Theme.accent : (chipMa.containsMouse ? Theme.hover : Theme.panelAlt)
                Text { id: chipText; anchors.centerIn: parent; text: modelData; font.pixelSize: 13; font.weight: Font.Medium
                       color: root.value === modelData ? "white" : Theme.text }
                MouseArea { id: chipMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.setWpm(modelData) }
            }
        }
    }
}
