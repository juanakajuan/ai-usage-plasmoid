import QtQuick
import org.kde.kirigami as Kirigami

Item {
    id: tile

    required property var provider
    required property var store
    property bool singleMode: false
    property string barMetric: "both"
    property bool vertical: false

    readonly property real pad: Math.max(3, Math.round(Kirigami.Units.smallSpacing * 0.75))
    readonly property real gap: Math.max(3, Math.round(pad * 0.75))
    readonly property real dotSize: 5

    readonly property var fivePct: provider && provider.fiveHour ? provider.fiveHour.usedPercent : null
    readonly property var weekPct: provider && provider.weekly ? provider.weekly.usedPercent : null
    readonly property real highestPct: store ? store.providerHighest(provider) : 0

    readonly property bool hasWarning: Boolean(provider && (provider.status !== "ok" || provider.stale))
    readonly property bool isError: Boolean(provider && (provider.status === "error" || provider.status === "auth_expired"))

    readonly property url logoSource: {
        if (!provider || !provider.id)
            return ""
        if (provider.id === "claude" || provider.id === "codex" || provider.id === "agy" || provider.id === "opencode-go")
            return Qt.resolvedUrl("../images/" + provider.id + ".svg")
        return ""
    }
    readonly property bool hasLogo: logoSource.toString().length > 0
    readonly property bool maskLogo: Boolean(provider && (provider.id === "codex" || provider.id === "opencode-go"))
    readonly property int iconSize: Math.max(12, Math.round(Kirigami.Theme.defaultFont.pixelSize * (vertical ? 1.0 : 1.1)))

    readonly property string labelStr: {
        if (!provider)
            return ""
        if (singleMode)
            return provider.name || provider.shortLabel || ""
        return provider.shortLabel || provider.name || ""
    }

    readonly property string metricStr: {
        if (!store || !provider)
            return "--"
        if (barMetric === "both") {
            const f = store.formatPercent(fivePct)
            const w = store.formatPercent(weekPct)
            return singleMode ? ("5h " + f + " · W " + w) : (f + " · " + w)
        }
        if (barMetric === "highest")
            return store.formatPercent(highestPct)
        if (barMetric === "fiveHour")
            return store.formatPercent(fivePct)
        return store.formatPercent(weekPct)
    }

    readonly property bool hot: {
        if (barMetric === "fiveHour")
            return fivePct !== null && Number(fivePct) >= 90
        if (barMetric === "weekly")
            return weekPct !== null && Number(weekPct) >= 90
        return highestPct >= 90
    }

    readonly property var singleBarPct: {
        if (barMetric === "fiveHour")
            return fivePct
        if (barMetric === "weekly")
            return weekPct
        return highestPct
    }

    readonly property int barCount: barMetric === "both" ? 2 : 1
    readonly property real barWidth: Math.max(2, Math.round(height * 0.07))
    readonly property real barGap: 2
    readonly property real barsWidth: barCount * barWidth + (barCount - 1) * barGap
    readonly property real barHeight: Math.max(8, Math.round(height * 0.55))
    readonly property real badgeWidth: hasLogo ? iconSize : labelMetrics.advanceWidth

    implicitWidth: {
        const contentWidth = badgeWidth + valueMetrics.advanceWidth + (hasWarning ? dotSize + gap : 0)
        const base = contentWidth + gap * 2 + barsWidth + pad * 2
        return vertical ? Math.max(badgeWidth, valueMetrics.advanceWidth) + gap + barsWidth + pad * 2 : base
    }
    implicitHeight: vertical
        ? Math.round(Kirigami.Theme.defaultFont.pixelSize * 2.7)
        : Math.round(Kirigami.Theme.defaultFont.pixelSize * 1.9)

    TextMetrics { id: labelMetrics; font: labelText.font; text: tile.labelStr }
    TextMetrics { id: valueMetrics; font: valueText.font; text: tile.metricStr }

    Rectangle {
        anchors.fill: parent
        radius: Kirigami.Units.cornerRadius
        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)
    }

    // Compact vertical micro progress bars
    Row {
        visible: tile.barCount > 0
        anchors {
            right: parent.right
            rightMargin: tile.pad
            verticalCenter: parent.verticalCenter
        }
        height: tile.barHeight
        spacing: tile.barGap

        Repeater {
            model: tile.barMetric === "both" ? [tile.fivePct, tile.weekPct] : [tile.singleBarPct]

            delegate: Rectangle {
                required property var modelData

                width: tile.barWidth
                height: tile.barHeight
                radius: width / 2
                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.14)

                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: parent.height * (tile.store ? tile.store.clampFraction(modelData) : 0)
                    radius: width / 2
                    color: tile.store ? tile.store.meterColor(modelData) : Kirigami.Theme.highlightColor
                    Behavior on height { NumberAnimation { duration: Kirigami.Units.shortDuration } }
                }
            }
        }
    }

    // Horizontal layout
    Row {
        visible: !tile.vertical
        anchors.verticalCenter: parent.verticalCenter
        x: tile.pad
        spacing: tile.gap

        Rectangle {
            visible: tile.hasWarning
            width: tile.dotSize
            height: tile.dotSize
            radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            color: tile.isError ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.neutralTextColor
        }

        Kirigami.Icon {
            visible: tile.hasLogo
            source: tile.logoSource
            isMask: tile.maskLogo
            color: tile.maskLogo ? Kirigami.Theme.textColor : "transparent"
            width: tile.iconSize
            height: tile.iconSize
            anchors.verticalCenter: parent.verticalCenter
        }

        Text {
            id: labelText
            visible: !tile.hasLogo
            text: tile.labelStr
            color: Kirigami.Theme.highlightColor
            font.pixelSize: Math.round(Kirigami.Theme.defaultFont.pixelSize * 0.85)
            font.weight: Font.Bold
            anchors.baseline: valueText.baseline
        }

        Text {
            id: valueText
            width: valueMetrics.advanceWidth
            horizontalAlignment: Text.AlignRight
            text: tile.metricStr
            color: tile.hot ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
            font.family: "monospace"
            font.pixelSize: Kirigami.Theme.defaultFont.pixelSize
            font.weight: Font.DemiBold
        }
    }

    // Vertical panel layout
    Column {
        visible: tile.vertical
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.horizontalCenterOffset: -(tile.barsWidth + tile.gap) / 2
        anchors.verticalCenter: parent.verticalCenter
        spacing: 1

        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 3

            Rectangle {
                visible: tile.hasWarning
                width: tile.dotSize
                height: tile.dotSize
                radius: width / 2
                anchors.verticalCenter: parent.verticalCenter
                color: tile.isError ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.neutralTextColor
            }

            Kirigami.Icon {
                visible: tile.hasLogo
                source: tile.logoSource
                isMask: tile.maskLogo
                color: tile.maskLogo ? Kirigami.Theme.textColor : "transparent"
                width: tile.iconSize
                height: tile.iconSize
                anchors.verticalCenter: parent.verticalCenter
            }

            Text {
                visible: !tile.hasLogo
                text: tile.labelStr
                color: Kirigami.Theme.highlightColor
                font.pixelSize: Math.round(Kirigami.Theme.defaultFont.pixelSize * 0.78)
                font.weight: Font.Bold
            }
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: tile.metricStr
            color: tile.hot ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
            font.family: "monospace"
            font.pixelSize: Math.round(Kirigami.Theme.defaultFont.pixelSize * 0.85)
            font.weight: Font.DemiBold
        }
    }
}
