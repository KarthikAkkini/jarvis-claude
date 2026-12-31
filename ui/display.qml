import QtQuick
import QtQuick.Window

Window {
    id: win
    visible: false; color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
    property string mode: "hidden"           // hidden, full (talking) or side (Jarvis is working, or you are)
    property string status: ""
    property string heard: ""
    property string said: ""
    property string note: ""
    property real level: 0
    property bool busy: false
    property color a: "#38e1ff"; property color b: "#2f6bff"; property color c: "#b45aff"
    property var cards: []
    property string clock: ""; property string day: ""
    property real t: 0; property real wave: 0
    readonly property bool full: mode === "full"
    readonly property bool shown: mode !== "hidden"
    readonly property real u: height / 1080
    readonly property string face: "Bahnschrift"
    signal gone()
    Behavior on a { ColorAnimation { duration: 500 } }
    Behavior on b { ColorAnimation { duration: 500 } }
    Behavior on c { ColorAnimation { duration: 500 } }
    Behavior on level { NumberAnimation { duration: 90 } }
    FrameAnimation { running: win.visible; onTriggered: win.t += frameTime }
    NumberAnimation { id: burst; target: win; property: "wave"; from: 0.001; to: 1; duration: 1100; easing.type: Easing.OutCubic }
    onModeChanged: { if (mode === "full") burst.restart(); if (shown) visible = true; else leave.restart() }
    Timer { id: leave; interval: 650; onTriggered: if (!win.shown) { win.visible = false; steps.clear(); win.gone() } }
    function step(text) { if (steps.count) steps.setProperty(steps.count - 1, "done", true); steps.append({ text: text, done: false }); while (steps.count > 6) steps.remove(0) }
    function finishSteps() { if (steps.count) steps.setProperty(steps.count - 1, "done", true) }
    function clearSteps() { steps.clear() }
    ListModel { id: steps }

    ShaderEffect {
        id: edge; width: win.width; height: win.height
        layer.enabled: true; layer.smooth: true; layer.textureSize: Qt.size(win.width / 2, win.height / 2)
        opacity: win.shown ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 450 } }
        property real time: win.t; property real level: win.level; property real wave: win.wave >= 1 ? 0 : win.wave
        property real veil: win.full ? 1 : 0; Behavior on veil { NumberAnimation { duration: 600; easing.type: Easing.InOutQuad } }
        property real aspect: win.width / win.height
        property color c1: win.a; property color c2: win.b; property color c3: win.c
        fragmentShader: "edge.frag.qsb"
    }
    ShaderEffect {
        id: core; readonly property real big: 760 * win.u
        width: big; height: big; x: (win.width - big) / 2; y: win.height * 0.42 - big / 2
        opacity: win.full ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 450 } }
        visible: opacity > 0.01
        property real time: win.t; property real level: win.level
        property real energy: win.busy ? 1 : 0; Behavior on energy { NumberAnimation { duration: 900 } }
        property real open: win.full ? 1 : 0.2; Behavior on open { NumberAnimation { duration: 900; easing.type: Easing.OutBack } }
        property color c1: win.a; property color c2: win.b; property color c3: win.c
        fragmentShader: "core.frag.qsb"
    }
    component Label: Text { font.family: win.face; color: "#eaf9ff"; textFormat: Text.PlainText }

    // ---- top left: the time and the state
    Column {
        x: 70 * win.u; y: 56 * win.u; spacing: 2 * win.u
        opacity: win.full ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 500 } }
        Label { text: win.clock; font.pixelSize: 72 * win.u; font.weight: Font.Light }
        Label { text: win.day; font.pixelSize: 21 * win.u; color: win.a }
    }
    Label {
        x: win.width - width - 70 * win.u; y: 74 * win.u; text: "J.A.R.V.I.S"
        font.pixelSize: 26 * win.u; font.letterSpacing: 9 * win.u; color: win.a
        opacity: win.full ? 0.95 : 0; Behavior on opacity { NumberAnimation { duration: 500 } }
    }
    // ---- right: what's waiting for you
    Column {
        x: win.width - width - 70 * win.u; y: win.height * 0.27; spacing: 14 * win.u; width: 380 * win.u
        Repeater {
            model: win.cards
            Rectangle {
                id: card; required property var modelData; required property int index
                width: 380 * win.u; height: body.height + 34 * win.u; radius: 14 * win.u; color: "#b3061426"; border.width: 1; border.color: Qt.alpha(win.a, 0.35)
                property real k: win.full ? 1 : 0
                Behavior on k { SequentialAnimation { PauseAnimation { duration: win.full ? 350 + card.index * 130 : 0 } NumberAnimation { duration: 480; easing.type: Easing.OutCubic } } }
                opacity: k; transform: Translate { x: (1 - card.k) * 90 * win.u }
                Rectangle { width: 3 * win.u; height: parent.height - 28 * win.u; x: 12 * win.u; y: 14 * win.u; radius: 2; color: win.a }
                Column {
                    id: body; x: 30 * win.u; y: 16 * win.u; width: parent.width - 48 * win.u; spacing: 5 * win.u
                    Label { text: card.modelData.title; font.pixelSize: 17 * win.u; color: win.a }
                    Label { text: card.modelData.text; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 21 * win.u; maximumLineCount: 4; elide: Text.ElideRight }
                }
            }
        }
    }
    // ---- what Jarvis is doing: left when full screen, above the corner orb while it works
    Column {
        id: feed; spacing: 10 * win.u; width: 400 * win.u
        x: win.full ? 70 * win.u : win.width - width - 34 * win.u
        y: win.full ? win.height * 0.27 : win.height - height - 150 * win.u
        opacity: win.shown ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 400 } }
        Repeater {
            model: steps
            Rectangle {
                id: row; required property string text; required property bool done
                width: 400 * win.u; height: line.height + 22 * win.u; radius: 12 * win.u
                color: win.full ? "#80061426" : "#e6061426"; border.width: 1; border.color: Qt.alpha(win.a, done ? 0.15 : 0.6)
                opacity: 0; Component.onCompleted: opacity = 1; Behavior on opacity { NumberAnimation { duration: 300 } }
                Rectangle { id: dot; width: 9 * win.u; height: width; radius: width / 2; x: 17 * win.u; anchors.verticalCenter: parent.verticalCenter; color: row.done ? "#5a8a98" : win.a
                    SequentialAnimation on opacity { running: !row.done; loops: Animation.Infinite; NumberAnimation { to: 0.25; duration: 500 } NumberAnimation { to: 1; duration: 500 } } }
                Label { id: line; x: 40 * win.u; width: parent.width - 54 * win.u; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                    text: row.text; font.pixelSize: 19 * win.u; color: row.done ? "#a9c6d0" : "#ffffff" }
            }
        }
    }
    // ---- bottom: subtitles
    Column {
        x: (win.width - width) / 2; y: win.height * 0.775; width: 1180 * win.u; spacing: 14 * win.u
        opacity: win.full ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 400 } }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: win.status; font.pixelSize: 21 * win.u; color: win.a }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
            text: win.said !== "" ? win.said : win.heard !== "" ? "\u201c" + win.heard + "\u201d" : win.note
            font.pixelSize: 33 * win.u; color: win.said !== "" ? "#ffffff" : "#bfe4ef" }
    }
}
