import QtQuick
import "."

// Accuracy meter: target WPM / measured typing WPM / measured delivery WPM / deviation.
Rectangle {
    id: root
    width: 250
    height: lines.height + 20
    radius: 10
    color: "#cc0b1420"
    border.color: "#33ffffff"

    function f(v, d) { return Number(v).toFixed(d) }

    Column {
        id: lines
        x: 12; y: 10
        spacing: 3
        Text { text: "" + Theme.tr("Combo accuracy"); color: "#8fc3ff"; font.pixelSize: 12; font.weight: Font.Bold }
        Text { text: Theme.tr("Target WPM") + ": " + backend.metrics.targetWpm + "  (" + backend.metrics.method + ")"; color: "white"; font.pixelSize: 12; font.family: "Consolas" }
        Text { text: Theme.tr("Actual WPM (typing)") + ": " + root.f(backend.metrics.typingWpm, 1); color: "white"; font.pixelSize: 12; font.family: "Consolas" }
        Text { text: Theme.tr("Actual WPM (delivery)") + ": " + root.f(backend.metrics.deliveryWpm, 1); color: "white"; font.pixelSize: 12; font.family: "Consolas" }
        Text {
            text: Theme.tr("Deviation, ms") + ": " + root.f(backend.metrics.deviationMs, 2) + "  (last " + root.f(backend.metrics.lastErrorMs, 2) + ")"
            color: Math.abs(backend.metrics.deviationMs) < 10 ? "#7be39a" : "#ffb86b"
            font.pixelSize: 12; font.family: "Consolas"
        }
    }
}
