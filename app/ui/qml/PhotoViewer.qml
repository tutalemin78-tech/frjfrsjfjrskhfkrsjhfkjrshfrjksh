import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Full-size photo viewer: wheel = zoom, drag = move (when zoomed), double click = reset, Esc = close.
Popup {
    id: root
    parent: Overlay.overlay
    modal: true
    dim: false
    padding: 0
    x: 0; y: 0
    width: Overlay.overlay ? Overlay.overlay.width : 800
    height: Overlay.overlay ? Overlay.overlay.height : 600
    closePolicy: Popup.CloseOnEscape

    property string source: ""
    property string title: ""
    property real zoom: 1

    function show(url, name) {
        source = url
        title = name
        resetView()
        open()
    }
    function resetView() { zoom = 1; holder.x = 0; holder.y = 0 }

    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 140 } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 100 } }
    background: Rectangle { color: "#EE000000" }

    contentItem: Item {
        id: stage
        clip: true

        // click on the dark area closes the viewer
        MouseArea { anchors.fill: parent; onClicked: root.close() }

        Item {
            id: holder
            width: stage.width
            height: stage.height
            scale: root.zoom
            Image {
                id: img
                anchors.fill: parent
                anchors.topMargin: 64; anchors.bottomMargin: 24; anchors.leftMargin: 24; anchors.rightMargin: 24
                source: root.source
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                smooth: true
                mipmap: true
            }
            DragHandler { enabled: root.zoom > 1.01 }
            TapHandler { onDoubleTapped: root.resetView() }
        }
        WheelHandler {
            onWheel: (e) => {
                var f = e.angleDelta.y > 0 ? 1.15 : 1 / 1.15
                root.zoom = Math.max(1, Math.min(6, root.zoom * f))
                if (root.zoom <= 1.01) { holder.x = 0; holder.y = 0 }
            }
        }
        BusyIndicator { anchors.centerIn: parent; running: img.status === Image.Loading; visible: running }

        // top bar
        Rectangle {
            anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
            height: 56
            color: "#66000000"
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 18; anchors.rightMargin: 10
                spacing: 10
                Text { Layout.fillWidth: true; text: root.title; color: "white"; font.pixelSize: 15; elide: Text.ElideMiddle }
                SmallButton { label: "" + Theme.tr("Save as…"); onClicked: backend.savePhotoAs(root.source) }
                IconButton { icon: "✕"; size: 36; iconSize: 18; iconColor: "white"; onClicked: root.close() }
            }
        }
    }
}
