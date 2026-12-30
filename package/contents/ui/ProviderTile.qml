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
    readonly property var fiveLeft: store ? store.remainingPercent(fivePct) : null
    readonly property var weekLeft: store ? store.remainingPercent(weekPct) : null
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
            const f = store.formatRemaining(fivePct)
            const w = store.formatRemaining(weekPct)
            return singleMode ? ("5h " + f + " · W " + w) : (f + " · " + w)
        }
        if (barMetric === "highest")
            return store.formatRemaining(highestPct)
        if (barMetric === "fiveHour")
            return store.formatRemaining(fivePct)
        return store.formatRemaining(weekPct)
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
    readonly property var singleBarLeft: store ? store.remainingPercent(singleBarPct) : null

    readonly property int barHeight: Math.max(2, Math.round(height * 0.10))
    readonly property real badgeWidth: hasLogo ? iconSize : labelMetrics.advanceWidth

    implicitWidth: vertical
        ? Math.max(badgeWidth, valueMetrics.advanceWidth) + pad * 2
        : badgeWidth + valueMetrics.advanceWidth + gap + pad * 2 + (hasWarning ? dotSize + gap : 0)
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

    // Dual micro progress bars when showing both metrics
    Item {
        visible: tile.barMetric === "both"
        anchors {
            left: parent.left
            right: parent.right
            bottom: parent.bottom
            leftMargin: tile.pad
            rightMargin: tile.pad
            bottomMargin: Math.max(2, Math.round(tile.pad * 0.5))
        }
        height: tile.barHeight

        readonly property real gap: 3
        readonly property real halfWidth: Math.max(0, (width - gap) / 2)

        Rectangle {
            x: 0
            width: parent.halfWidth
            height: parent.height
            radius: height / 2
            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.14)

            Rectangle {
                width: parent.width * (tile.store ? tile.store.clampFraction(tile.fiveLeft) : 0)
                height: parent.height
                radius: parent.radius
                color: tile.store ? tile.store.meterColor(tile.fivePct) : Kirigami.Theme.highlightColor
                Behavior on width { NumberAnimation { duration: Kirigami.Units.shortDuration } }
            }
        }

        Rectangle {
            x: parent.halfWidth + parent.gap
            width: parent.halfWidth
            height: parent.height
            radius: height / 2
            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.14)

            Rectangle {
                width: parent.width * (tile.store ? tile.store.clampFraction(tile.weekLeft) : 0)
                height: parent.height
                radius: parent.radius
                color: tile.store ? tile.store.meterColor(tile.weekPct) : Kirigami.Theme.highlightColor
                Behavior on width { NumberAnimation { duration: Kirigami.Units.shortDuration } }
            }
        }
    }

    // Single micro progress bar when showing one metric
    Rectangle {
        visible: tile.barMetric !== "both"
        anchors {
            left: parent.left
            right: parent.right
            bottom: parent.bottom
            leftMargin: tile.pad
            rightMargin: tile.pad
            bottomMargin: Math.max(2, Math.round(tile.pad * 0.5))
        }
        height: tile.barHeight
        radius: height / 2
        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.14)

        Rectangle {
            width: parent.width * (tile.store ? tile.store.clampFraction(tile.singleBarLeft) : 0)
            height: parent.height
            radius: parent.radius
            color: tile.store ? tile.store.meterColor(tile.singleBarPct) : Kirigami.Theme.highlightColor
            Behavior on width { NumberAnimation { duration: Kirigami.Units.shortDuration } }
        }
    }

    // Horizontal layout
    Row {
        visible: !tile.vertical
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: -Math.max(1, Math.round(tile.barHeight * 0.6))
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
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: -Math.max(1, Math.round(tile.barHeight * 0.6))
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
