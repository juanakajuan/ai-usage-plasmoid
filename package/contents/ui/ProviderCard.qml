import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Rectangle {
    id: card

    required property var provider
    required property var store
    property bool isPinned: false

    signal pinToggled(string providerId)

    function tr(str) {
        return typeof i18n === "function" ? i18n(str) : str
    }

    function trReset(countdown) {
        if (!countdown)
            return ""
        return typeof i18n === "function" ? i18n("Resets in %1", countdown) : ("Resets in " + countdown)
    }

    readonly property bool hasStatusBanner: Boolean(provider && (provider.status !== "ok" || provider.stale))
    readonly property bool isErrorStatus: Boolean(provider && (provider.status === "error" || provider.status === "auth_expired"))
    readonly property color bannerAccent: isErrorStatus ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.neutralTextColor
    readonly property var extraLimits: (provider && provider.extraLimits && provider.extraLimits.length > 0) ? provider.extraLimits : []

    readonly property string resolvedStatusText: {
        if (!provider)
            return ""
        if (provider.statusText && provider.statusText.length > 0)
            return provider.statusText
        if (provider.status === "auth_expired")
            return tr("Authentication expired")
        if (provider.status === "limits_paused")
            return tr("Usage limits paused")
        if (provider.status === "error")
            return tr("Unable to fetch usage")
        if (provider.stale || provider.status === "stale")
            return tr("Showing cached data")
        return ""
    }

    implicitWidth: Math.max(Kirigami.Units.gridUnit * 16, contentCol.implicitWidth + Kirigami.Units.largeSpacing * 2)
    implicitHeight: contentCol.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Math.round(Kirigami.Units.cornerRadius * 1.5)
    color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)
    border.width: 1
    border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)

    component MeterBlock: ColumnLayout {
        id: meter
        property string title: ""
        property var usedPercent: null
        property string resetsAt: ""
        property int barHeight: 6

        readonly property string resetLabel: card.trReset(card.store ? card.store.formatReset(resetsAt) : "")
        readonly property var remainingPct: card.store ? card.store.remainingPercent(usedPercent) : null
        readonly property color fillColor: card.store ? card.store.meterColor(usedPercent) : Kirigami.Theme.highlightColor
        readonly property bool isElevated: usedPercent !== null && usedPercent !== undefined && Number(usedPercent) >= 70

        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            QQC2.Label {
                text: meter.title
                color: Kirigami.Theme.textColor
                font.pixelSize: Kirigami.Theme.defaultFont.pixelSize
            }

            QQC2.Label {
                text: card.store ? card.store.formatRemainingLabel(meter.usedPercent) : "--"
                color: meter.isElevated ? meter.fillColor : Kirigami.Theme.textColor
                font.family: "monospace"
                font.weight: Font.DemiBold
                font.pixelSize: Kirigami.Theme.defaultFont.pixelSize
            }

            Item { Layout.fillWidth: true }

            QQC2.Label {
                visible: meter.resetLabel.length > 0
                text: meter.resetLabel
                color: Kirigami.Theme.disabledTextColor
                font.pixelSize: Kirigami.Theme.smallFont.pixelSize
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: meter.barHeight
            implicitHeight: meter.barHeight
            radius: height / 2
            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.12)

            Rectangle {
                width: parent.width * (card.store ? card.store.clampFraction(meter.remainingPct) : 0)
                height: parent.height
                radius: parent.radius
                color: meter.fillColor
                Behavior on width { NumberAnimation { duration: Kirigami.Units.shortDuration } }
            }
        }
    }

    ColumnLayout {
        id: contentCol
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.mediumSpacing

        // Header row: Logo + Name + Plan pill + Pin button
        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                readonly property string pid: card.provider ? (card.provider.id || "") : ""
                readonly property bool isMonochrome: pid === "codex" || pid === "opencode-go"
                visible: pid === "claude" || pid === "codex" || pid === "agy" || pid === "opencode-go"
                source: visible ? Qt.resolvedUrl("../images/" + pid + ".svg") : ""
                isMask: isMonochrome
                color: isMonochrome ? Kirigami.Theme.textColor : "transparent"
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
            }

            QQC2.Label {
                text: card.provider ? (card.provider.name || card.provider.id || "") : ""
                font.weight: Font.Bold
                font.pixelSize: Math.round(Kirigami.Theme.defaultFont.pixelSize * 1.1)
                color: Kirigami.Theme.textColor
            }

            Rectangle {
                visible: Boolean(card.provider && card.provider.plan && card.provider.plan.length > 0)
                implicitWidth: planLabel.implicitWidth + Kirigami.Units.mediumSpacing * 2
                implicitHeight: planLabel.implicitHeight + Kirigami.Units.smallSpacing
                radius: height / 2
                color: Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.16)

                QQC2.Label {
                    id: planLabel
                    anchors.centerIn: parent
                    text: card.provider ? (card.provider.plan || "") : ""
                    color: Kirigami.Theme.highlightColor
                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                    font.weight: Font.Medium
                }
            }

            Item { Layout.fillWidth: true }

            QQC2.ToolButton {
                id: pinBtn
                icon.name: card.isPinned ? "window-pin" : "pin"
                checked: card.isPinned
                flat: !card.isPinned
                display: QQC2.AbstractButton.IconOnly
                implicitWidth: Kirigami.Units.iconSizes.smallMedium + Kirigami.Units.smallSpacing * 2
                implicitHeight: implicitWidth
                onClicked: if (card.provider) card.pinToggled(card.provider.id)

                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: card.isPinned ? card.tr("Pinned to panel") : card.tr("Pin to panel")
            }
        }

        // 5-Hour Session meter
        MeterBlock {
            Layout.fillWidth: true
            visible: Boolean(card.provider && card.provider.fiveHour)
            title: (card.provider && card.provider.fiveHour && card.provider.fiveHour.label)
                ? card.provider.fiveHour.label : card.tr("5-Hour Session")
            usedPercent: (card.provider && card.provider.fiveHour) ? card.provider.fiveHour.usedPercent : null
            resetsAt: (card.provider && card.provider.fiveHour && card.provider.fiveHour.resetsAt)
                ? card.provider.fiveHour.resetsAt : ""
        }

        // Weekly Limit meter
        MeterBlock {
            Layout.fillWidth: true
            visible: Boolean(card.provider && card.provider.weekly)
            title: (card.provider && card.provider.weekly && card.provider.weekly.label)
                ? card.provider.weekly.label : card.tr("Weekly Limit")
            usedPercent: (card.provider && card.provider.weekly) ? card.provider.weekly.usedPercent : null
            resetsAt: (card.provider && card.provider.weekly && card.provider.weekly.resetsAt)
                ? card.provider.weekly.resetsAt : ""
        }

        // Extra / Model Limits section
        ColumnLayout {
            Layout.fillWidth: true
            visible: card.extraLimits.length > 0
            spacing: Kirigami.Units.smallSpacing

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                implicitHeight: 1
                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.08)
            }

            QQC2.Label {
                text: card.tr("Model & Extra Limits")
                color: Kirigami.Theme.disabledTextColor
                font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                font.weight: Font.Medium
            }

            Repeater {
                model: card.extraLimits
                delegate: ColumnLayout {
                    id: extraItem
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 2

                    readonly property string extraReset: card.store ? card.store.formatReset(modelData.resetsAt || "") : ""
                    readonly property color extraColor: card.store ? card.store.meterColor(modelData.usedPercent) : Kirigami.Theme.highlightColor

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing

                        QQC2.Label {
                            text: extraItem.modelData.label || ""
                            color: Kirigami.Theme.textColor
                            font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }

                        QQC2.Label {
                            visible: extraItem.extraReset.length > 0
                            text: extraItem.extraReset
                            color: Kirigami.Theme.disabledTextColor
                            font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                        }

                        QQC2.Label {
                            text: card.store ? card.store.formatRemainingLabel(extraItem.modelData.usedPercent) : "--"
                            color: Number(extraItem.modelData.usedPercent) >= 70 ? extraItem.extraColor : Kirigami.Theme.textColor
                            font.family: "monospace"
                            font.weight: Font.DemiBold
                            font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 4
                        implicitHeight: 4
                        radius: 2
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.12)

                        Rectangle {
                            width: parent.width * (card.store ? card.store.clampFraction(card.store.remainingPercent(extraItem.modelData.usedPercent)) : 0)
                            height: parent.height
                            radius: parent.radius
                            color: extraItem.extraColor
                            Behavior on width { NumberAnimation { duration: Kirigami.Units.shortDuration } }
                        }
                    }
                }
            }
        }

        // Status / help banner
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: implicitHeight
            visible: card.hasStatusBanner
            implicitHeight: bannerRow.implicitHeight + Kirigami.Units.mediumSpacing * 2
            radius: Kirigami.Units.cornerRadius
            color: Qt.rgba(card.bannerAccent.r, card.bannerAccent.g, card.bannerAccent.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(card.bannerAccent.r, card.bannerAccent.g, card.bannerAccent.b, 0.32)

            RowLayout {
                id: bannerRow
                anchors {
                    left: parent.left
                    right: parent.right
                    verticalCenter: parent.verticalCenter
                    margins: Kirigami.Units.mediumSpacing
                }
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Icon {
                    source: card.isErrorStatus ? "dialog-error-symbolic" : "dialog-warning-symbolic"
                    color: card.bannerAccent
                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                    Layout.preferredHeight: Kirigami.Units.iconSizes.small
                    Layout.alignment: Qt.AlignTop
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2

                    QQC2.Label {
                        Layout.fillWidth: true
                        text: card.resolvedStatusText
                        color: Kirigami.Theme.textColor
                        font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                        font.weight: Font.DemiBold
                        wrapMode: Text.WordWrap
                    }

                    QQC2.Label {
                        Layout.fillWidth: true
                        visible: Boolean(card.provider && card.provider.helpText && card.provider.helpText.length > 0)
                        text: card.provider ? (card.provider.helpText || "") : ""
                        color: Kirigami.Theme.disabledTextColor
                        font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }
}
