import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami

PlasmoidItem {
    id: root

    readonly property string displayMode: Plasmoid.configuration.displayMode
    readonly property string pinnedProvider: Plasmoid.configuration.pinnedProvider
    readonly property string barMetric: Plasmoid.configuration.barMetric
    readonly property string hiddenProvidersRaw: Plasmoid.configuration.hiddenProviders

    readonly property var hiddenSet: {
        const set = {}
        const parts = (hiddenProvidersRaw || "").split(",")
        for (let i = 0; i < parts.length; ++i) {
            const id = parts[i].trim()
            if (id.length > 0)
                set[id] = true
        }
        return set
    }

    readonly property var visibleProviders: {
        const list = []
        const all = usageStore.providers || []
        for (let i = 0; i < all.length; ++i) {
            const p = all[i]
            if (p && !hiddenSet[p.id])
                list.push(p)
        }
        return list
    }

    readonly property var activeSingleProvider: {
        if (visibleProviders.length === 0)
            return null
        if (pinnedProvider.length > 0) {
            for (let i = 0; i < visibleProviders.length; ++i) {
                if (visibleProviders[i].id === pinnedProvider)
                    return visibleProviders[i]
            }
        }
        return visibleProviders[0]
    }

    readonly property var highestProvider: {
        if (visibleProviders.length === 0)
            return null
        let best = visibleProviders[0]
        let maxVal = usageStore.providerHighest(best)
        for (let i = 1; i < visibleProviders.length; ++i) {
            const val = usageStore.providerHighest(visibleProviders[i])
            if (val > maxVal) {
                maxVal = val
                best = visibleProviders[i]
            }
        }
        return best
    }

    readonly property var overallHighest: highestProvider ? usageStore.providerHighest(highestProvider) : null

    function cycleDisplayMode() {
        if (visibleProviders.length === 0) {
            Plasmoid.configuration.displayMode = (displayMode === "icon") ? "all" : "icon"
            return
        }
        if (displayMode === "all") {
            Plasmoid.configuration.pinnedProvider = visibleProviders[0].id
            Plasmoid.configuration.displayMode = "single"
            return
        }
        if (displayMode === "single") {
            const currentId = activeSingleProvider ? activeSingleProvider.id : ""
            let idx = -1
            for (let i = 0; i < visibleProviders.length; ++i) {
                if (visibleProviders[i].id === currentId) {
                    idx = i
                    break
                }
            }
            if (idx >= 0 && idx + 1 < visibleProviders.length) {
                Plasmoid.configuration.pinnedProvider = visibleProviders[idx + 1].id
            } else {
                Plasmoid.configuration.displayMode = "icon"
            }
            return
        }
        Plasmoid.configuration.displayMode = "all"
    }

    function togglePin(providerId) {
        if (displayMode === "single" && activeSingleProvider && activeSingleProvider.id === providerId) {
            Plasmoid.configuration.displayMode = "all"
        } else {
            Plasmoid.configuration.pinnedProvider = providerId
            Plasmoid.configuration.displayMode = "single"
        }
    }

    UsageStore {
        id: usageStore
        refreshInterval: Plasmoid.configuration.refreshInterval
    }

    toolTipMainText: i18n("AI Usage")
    toolTipSubText: {
        if (visibleProviders.length === 0)
            return i18n("No AI providers detected")
        const lines = []
        for (let i = 0; i < visibleProviders.length; ++i) {
            const p = visibleProviders[i]
            const parts = []
            if (p.fiveHour) {
                const r5 = usageStore.formatReset(p.fiveHour.resetsAt)
                parts.push("5h " + usageStore.formatPercent(p.fiveHour.usedPercent) + (r5 ? (" (" + r5 + ")") : ""))
            }
            if (p.weekly) {
                const rw = usageStore.formatReset(p.weekly.resetsAt)
                parts.push("W " + usageStore.formatPercent(p.weekly.usedPercent) + (rw ? (" (" + rw + ")") : ""))
            }
            lines.push((p.name || p.id) + ": " + (parts.length > 0 ? parts.join(" · ") : "--"))
        }
        return lines.join("\n")
    }

    compactRepresentation: MouseArea {
        id: compact

        readonly property bool vertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical
        readonly property bool showEmpty: root.visibleProviders.length === 0
        readonly property bool showIconMode: !showEmpty && root.displayMode === "icon"
        readonly property bool showSingleMode: !showEmpty && root.displayMode === "single"
        readonly property bool showAllMode: !showEmpty && !showIconMode && !showSingleMode

        readonly property real contentImplicitWidth: {
            if (showEmpty)
                return emptyIcon.implicitWidth + Kirigami.Units.smallSpacing * 2
            if (showIconMode)
                return iconModeLayout.implicitWidth + Kirigami.Units.smallSpacing * 2
            if (showSingleMode)
                return singleTile.implicitWidth
            return allGrid.implicitWidth
        }

        readonly property real contentImplicitHeight: {
            if (showEmpty)
                return emptyIcon.implicitHeight + Kirigami.Units.smallSpacing * 2
            if (showIconMode)
                return iconModeLayout.implicitHeight + Kirigami.Units.smallSpacing * 2
            if (showSingleMode)
                return singleTile.implicitHeight
            return allGrid.implicitHeight
        }

        Layout.minimumWidth: vertical ? 0 : contentImplicitWidth
        Layout.preferredWidth: Layout.minimumWidth
        Layout.minimumHeight: vertical ? contentImplicitHeight : 0
        Layout.preferredHeight: Layout.minimumHeight

        acceptedButtons: Qt.LeftButton | Qt.MiddleButton
        hoverEnabled: true
        onClicked: mouse => {
            if (mouse.button === Qt.MiddleButton)
                root.cycleDisplayMode()
            else
                root.expanded = !root.expanded
        }

        // Empty state: clickable icon
        Kirigami.Icon {
            id: emptyIcon
            visible: compact.showEmpty
            anchors.centerIn: parent
            source: "view-statistics"
            implicitWidth: Kirigami.Units.iconSizes.smallMedium
            implicitHeight: Kirigami.Units.iconSizes.smallMedium
            color: Kirigami.Theme.textColor
        }

        // Icon mode: highest-usage provider logo + %
        GridLayout {
            id: iconModeLayout
            visible: compact.showIconMode
            anchors.centerIn: parent
            columns: compact.vertical ? 1 : 2
            rowSpacing: 2
            columnSpacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                readonly property string pid: root.highestProvider ? (root.highestProvider.id || "") : ""
                readonly property bool hasLogo: pid === "claude" || pid === "codex" || pid === "agy"
                readonly property bool isMonochrome: pid === "codex"
                source: hasLogo ? Qt.resolvedUrl("../images/" + pid + ".svg") : "view-statistics"
                isMask: !hasLogo || isMonochrome
                color: (!hasLogo || isMonochrome) ? Kirigami.Theme.textColor : "transparent"
                Layout.alignment: Qt.AlignCenter
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
            }

            Text {
                Layout.alignment: Qt.AlignCenter
                text: usageStore.formatPercent(root.overallHighest)
                color: (root.overallHighest !== null && root.overallHighest >= 90)
                    ? Kirigami.Theme.negativeTextColor
                    : Kirigami.Theme.textColor
                font.family: "monospace"
                font.pixelSize: Kirigami.Theme.defaultFont.pixelSize
                font.weight: Font.DemiBold
            }
        }

        // Single provider mode
        ProviderTile {
            id: singleTile
            visible: compact.showSingleMode
            anchors.fill: parent
            provider: root.activeSingleProvider
            store: usageStore
            singleMode: true
            barMetric: root.barMetric
            vertical: compact.vertical
        }

        // All providers mode
        GridLayout {
            id: allGrid
            visible: compact.showAllMode
            anchors.fill: parent
            columns: compact.vertical ? 1 : Math.max(1, root.visibleProviders.length)
            rowSpacing: Kirigami.Units.smallSpacing
            columnSpacing: Kirigami.Units.smallSpacing

            Repeater {
                model: root.visibleProviders
                delegate: ProviderTile {
                    required property var modelData
                    Layout.fillHeight: !compact.vertical
                    Layout.fillWidth: compact.vertical
                    provider: modelData
                    store: usageStore
                    singleMode: false
                    barMetric: root.barMetric
                    vertical: compact.vertical
                }
            }
        }
    }

    fullRepresentation: PlasmaExtras.Representation {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 23
        Layout.minimumWidth: Kirigami.Units.gridUnit * 19
        Layout.preferredHeight: Math.min(
            Kirigami.Units.gridUnit * 32,
            Math.max(
                Kirigami.Units.gridUnit * 13,
                cardsCol.implicitHeight + Kirigami.Units.gridUnit * 6
            )
        )

        header: PlasmaExtras.PlasmoidHeading {
            RowLayout {
                anchors.fill: parent
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Heading {
                    level: 3
                    text: i18n("AI Usage")
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }

                // Compact segmented display-mode switcher
                RowLayout {
                    spacing: 2

                    Repeater {
                        model: [
                            { mode: "all", label: i18n("All") },
                            { mode: "single", label: i18n("Single") },
                            { mode: "icon", label: i18n("Icon") }
                        ]
                        delegate: QQC2.ToolButton {
                            required property var modelData
                            text: modelData.label
                            checkable: true
                            checked: root.displayMode === modelData.mode
                            flat: !checked
                            font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                            onClicked: Plasmoid.configuration.displayMode = modelData.mode
                        }
                    }
                }

                QQC2.ToolButton {
                    id: refreshBtn
                    icon.name: "view-refresh"
                    display: QQC2.AbstractButton.IconOnly
                    enabled: !usageStore.loading
                    onClicked: usageStore.refresh(true)

                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: i18n("Refresh usage")

                    RotationAnimator on rotation {
                        from: 0
                        to: 360
                        duration: 900
                        loops: Animation.Infinite
                        running: usageStore.loading
                        onRunningChanged: {
                            if (!running)
                                refreshBtn.rotation = 0
                        }
                    }
                }
            }
        }

        contentItem: Item {
            PlasmaExtras.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.largeSpacing * 4
                visible: root.visibleProviders.length === 0
                iconName: "view-statistics"
                text: i18n("No AI providers detected")
                explanation: usageStore.errorText.length > 0
                    ? usageStore.errorText
                    : i18n("Sign in to Claude Code, Codex, or AGY to see usage limits here.")
            }

            QQC2.ScrollView {
                anchors.fill: parent
                visible: root.visibleProviders.length > 0
                clip: true
                QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff

                ColumnLayout {
                    id: cardsCol
                    width: parent.width
                    spacing: Kirigami.Units.mediumSpacing

                    Item { height: Kirigami.Units.smallSpacing }

                    Repeater {
                        model: root.visibleProviders
                        delegate: ProviderCard {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.mediumSpacing
                            Layout.rightMargin: Kirigami.Units.mediumSpacing
                            provider: modelData
                            store: usageStore
                            isPinned: root.displayMode === "single"
                                && Boolean(root.activeSingleProvider)
                                && root.activeSingleProvider.id === modelData.id
                            onPinToggled: id => root.togglePin(id)
                        }
                    }

                    Item { height: Kirigami.Units.smallSpacing }
                }
            }
        }

        footer: PlasmaExtras.PlasmoidHeading {
            position: QQC2.ToolBar.Footer

            RowLayout {
                anchors.fill: parent
                spacing: Kirigami.Units.smallSpacing

                QQC2.Label {
                    Layout.fillWidth: true
                    text: {
                        if (usageStore.loading)
                            return i18n("Refreshing...")
                        if (usageStore.errorText.length > 0 && root.visibleProviders.length > 0)
                            return usageStore.errorText
                        if (usageStore.lastUpdated.length > 0)
                            return i18n("Updated %1", usageStore.lastUpdated)
                        return ""
                    }
                    color: (usageStore.errorText.length > 0 && !usageStore.loading)
                        ? Kirigami.Theme.neutralTextColor
                        : Kirigami.Theme.disabledTextColor
                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                    elide: Text.ElideRight
                }
            }
        }
    }
}
