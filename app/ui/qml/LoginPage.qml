import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Login window in the style of Telegram Desktop: phone -> code -> 2FA password, or QR code.
Rectangle {
    id: root
    color: Theme.panel
    readonly property string st: backend.ui.loginState
    property string prefix: "+7"
    readonly property var countries: [
        { name: "Russia", code: "+7" }, { name: "Ukraine", code: "+380" }, { name: "Belarus", code: "+375" },
        { name: "Kazakhstan", code: "+7" }, { name: "Uzbekistan", code: "+998" }, { name: "Georgia", code: "+995" },
        { name: "Armenia", code: "+374" }, { name: "Azerbaijan", code: "+994" }, { name: "Moldova", code: "+373" },
        { name: "Latvia", code: "+371" }, { name: "Lithuania", code: "+370" }, { name: "Estonia", code: "+372" },
        { name: "Poland", code: "+48" }, { name: "Germany", code: "+49" }, { name: "France", code: "+33" },
        { name: "Italy", code: "+39" }, { name: "Spain", code: "+34" }, { name: "Czechia", code: "+420" },
        { name: "Netherlands", code: "+31" }, { name: "United Kingdom", code: "+44" },
        { name: "United States", code: "+1" }, { name: "Canada", code: "+1" }, { name: "Turkey", code: "+90" },
        { name: "Israel", code: "+972" }, { name: "UAE", code: "+971" }, { name: "India", code: "+91" },
        { name: "China", code: "+86" }, { name: "Japan", code: "+81" }, { name: "Brazil", code: "+55" }
    ]

    Text {
        visible: backend.ui.addingAccount
        anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 20
        text: "← " + Theme.tr("Cancel")
        color: Theme.accent; font.pixelSize: 15
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.cancelAddAccount() }
    }

    ColumnLayout {
        id: card
        anchors.centerIn: parent
        width: Math.min(380, parent.width - 48)
        spacing: 14

        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            width: root.st === "qr" ? 72 : 120; height: width; radius: width / 2
            color: Theme.accent
            Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
            Text { anchors.centerIn: parent; text: "✈"; color: "white"; font.pixelSize: parent.width * 0.46 }
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            color: Theme.text; font.pixelSize: 28; font.weight: Font.Bold
            text: root.st === "code" ? backend.ui.loginPhone
                : root.st === "password" ? Theme.tr("Enter a Password")
                : root.st === "qr" ? Theme.tr("Log in to Telegram by QR Code")
                : Theme.tr("Sign in to Telegram")
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: Theme.subtext; font.pixelSize: 14
            visible: root.st !== "qr"
            text: root.st === "code" ? Theme.tr("We have sent you a code via Telegram or SMS. Enter it below.")
                : root.st === "password" ? Theme.tr("Your account is protected with an additional password.")
                : Theme.tr("Please confirm your country and enter your phone number.")
        }
        Text {
            Layout.fillWidth: true
            visible: backend.ui.loginError !== ""
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: Theme.danger; font.pixelSize: 14
            text: backend.ui.loginError
        }

        // ---- phone
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.st === "phone"
            spacing: 12
            ComboBox {
                id: country
                Layout.fillWidth: true; implicitHeight: 48
                model: root.countries
                textRole: "name"
                onActivated: root.prefix = root.countries[currentIndex].code
                contentItem: Text {
                    leftPadding: 12
                    text: country.displayText + "   " + root.prefix
                    color: Theme.text; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
                }
                background: Rectangle { radius: 10; color: Theme.panel; border.width: 1; border.color: Theme.divider }
            }
            TextField {
                id: phoneField
                Layout.fillWidth: true; implicitHeight: 48
                placeholderText: Theme.tr("Phone number")
                color: Theme.text; font.pixelSize: 16
                inputMethodHints: Qt.ImhDialableCharactersOnly
                leftPadding: 12
                background: Rectangle { radius: 10; color: Theme.panel; border.width: phoneField.activeFocus ? 2 : 1; border.color: phoneField.activeFocus ? Theme.accent : Theme.divider }
                Keys.onReturnPressed: nextBtn.clicked()
                Keys.onEnterPressed: nextBtn.clicked()
            }
            AccentButton {
                id: nextBtn
                Layout.fillWidth: true
                text: Theme.tr("NEXT")
                enabled: !backend.ui.loginBusy && phoneField.text.trim() !== ""
                onClicked: {
                    var t = phoneField.text.trim()
                    if (t.charAt(0) !== "+") t = root.prefix + t.replace(/\D/g, "")
                    backend.loginSendPhone(t)
                }
            }
            Text {
                Layout.alignment: Qt.AlignHCenter
                text: Theme.tr("Log in by QR Code")
                color: Theme.accent; font.pixelSize: 15
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.loginStartQr() }
            }
        }

        // ---- code
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.st === "code"
            spacing: 12
            TextField {
                id: codeField
                Layout.fillWidth: true; implicitHeight: 48
                placeholderText: Theme.tr("Code")
                color: Theme.text; font.pixelSize: 20; horizontalAlignment: Text.AlignHCenter
                inputMethodHints: Qt.ImhDigitsOnly
                background: Rectangle { radius: 10; color: Theme.panel; border.width: codeField.activeFocus ? 2 : 1; border.color: codeField.activeFocus ? Theme.accent : Theme.divider }
                Keys.onReturnPressed: codeBtn.clicked()
                Keys.onEnterPressed: codeBtn.clicked()
                onVisibleChanged: if (visible) { text = ""; forceActiveFocus() }
            }
            AccentButton {
                id: codeBtn
                Layout.fillWidth: true
                text: Theme.tr("NEXT")
                enabled: !backend.ui.loginBusy && codeField.text.trim() !== ""
                onClicked: backend.loginSubmitCode(codeField.text)
            }
            Text {
                Layout.alignment: Qt.AlignHCenter
                text: Theme.tr("Wrong number?")
                color: Theme.accent; font.pixelSize: 15
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.loginUsePhone() }
            }
        }

        // ---- 2FA password
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.st === "password"
            spacing: 12
            TextField {
                id: pwField
                Layout.fillWidth: true; implicitHeight: 48
                placeholderText: Theme.tr("Password")
                echoMode: TextInput.Password
                color: Theme.text; font.pixelSize: 16; leftPadding: 12
                background: Rectangle { radius: 10; color: Theme.panel; border.width: pwField.activeFocus ? 2 : 1; border.color: pwField.activeFocus ? Theme.accent : Theme.divider }
                Keys.onReturnPressed: pwBtn.clicked()
                Keys.onEnterPressed: pwBtn.clicked()
                onVisibleChanged: if (visible) { text = ""; forceActiveFocus() }
            }
            AccentButton {
                id: pwBtn
                Layout.fillWidth: true
                text: Theme.tr("NEXT")
                enabled: !backend.ui.loginBusy && pwField.text !== ""
                onClicked: backend.loginSubmitPassword(pwField.text)
            }
        }

        // ---- QR
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.st === "qr"
            spacing: 12
            Rectangle {
                Layout.alignment: Qt.AlignHCenter
                width: 244; height: 244; radius: 14; color: "white"
                border.color: Theme.divider
                Image {
                    anchors.centerIn: parent
                    width: 220; height: 220
                    source: backend.ui.qrSource
                    fillMode: Image.PreserveAspectFit
                    smooth: false
                    cache: false
                    opacity: status === Image.Ready ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: 200 } }
                }
                BusyIndicator { anchors.centerIn: parent; running: backend.ui.qrSource === "" }
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.subtext; font.pixelSize: 14
                lineHeight: 1.25
                text: "1. " + Theme.tr("Open Telegram on your phone") + "\n2. " + Theme.tr("Go to Settings → Devices → Link Desktop Device") + "\n3. " + Theme.tr("Point your phone at this screen to confirm login")
            }
            Text {
                Layout.alignment: Qt.AlignHCenter
                text: Theme.tr("Log in by phone number")
                color: Theme.accent; font.pixelSize: 15
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.loginUsePhone() }
            }
        }

        BusyIndicator {
            Layout.alignment: Qt.AlignHCenter
            running: backend.ui.loginBusy
            visible: running
            implicitWidth: 36; implicitHeight: 36
        }
    }
}
