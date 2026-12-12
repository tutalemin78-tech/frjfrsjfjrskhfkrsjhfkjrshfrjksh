pragma Singleton
import QtQuick

QtObject {
    id: theme
    property bool dark: false
    property var dict: ({})

    function tr(s) {
        var d = dict
        return (d && d[s] !== undefined) ? d[s] : s
    }

    // --- palette (Telegram Desktop light / night)
    readonly property color accent: dark ? "#5288c1" : "#3390ec"
    readonly property color accentText: "#ffffff"
    readonly property color panel: dark ? "#17212b" : "#ffffff"
    readonly property color panelAlt: dark ? "#242f3d" : "#f1f3f4"
    readonly property color text: dark ? "#f5f5f5" : "#000000"
    readonly property color subtext: dark ? "#7f91a4" : "#8e959b"
    readonly property color divider: dark ? "#0e1621" : "#e6e6e6"
    readonly property color hover: dark ? "#202b36" : "#f2f3f4"
    readonly property color selected: dark ? "#2b5278" : "#3390ec"
    readonly property color bubbleIn: dark ? "#182533" : "#ffffff"
    readonly property color bubbleOut: dark ? "#2b5278" : "#d3e9fc"
    readonly property color bubbleText: dark ? "#f5f5f5" : "#000000"
    readonly property color bubbleMeta: dark ? "#7da8d3" : "#6a9fd0"
    readonly property color wallTop: dark ? "#0f1b2d" : "#9fc6f0"
    readonly property color wallBottom: dark ? "#1d3557" : "#5a8fd4"
    readonly property color chip: "#66101c2e"
    readonly property color danger: "#e5484d"
    readonly property color success: "#3fc380"
    readonly property color unreadBadge: dark ? "#5288c1" : "#3390ec"
    readonly property color mutedBadge: dark ? "#4b5b6b" : "#c3c8cc"
    readonly property int fast: 120
    readonly property int medium: 220
    readonly property int sidebarMin: 300
}
