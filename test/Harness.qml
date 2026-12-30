import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import org.kde.kirigami as Kirigami
import "../package/contents/ui"

// Renders panel strips (all mode at 44px and 28px, single mode at 44px) and popup cards outside plasmashell.
// Run: qml6 test/Harness.qml -- /tmp/ai-usage-test.png
Window {
    id: win
    width: 560
    height: 820
    visible: true
    title: "AI Usage Preview"

    readonly property bool useLive: Qt.application.arguments.indexOf("--live") !== -1

    readonly property string outPath: {
        const last = Qt.application.arguments[Qt.application.arguments.length - 1]
        return last && last.endsWith(".png") ? last : ""
    }

    readonly property var samplePayload: ({
        schemaVersion: 1,
        updatedAt: "2026-12-12T22:00:00+00:00",
        providers: [
            {
                id: "claude",
                name: "Claude",
                shortLabel: "CL",
                plan: "Max 5x",
                status: "ok",
                statusText: "",
                helpText: "",
                stale: false,
                fetchedAtMs: 1797112800000,
                fiveHour: { label: "5-hour", usedPercent: 14.0, resetsAt: "2026-12-13T02:22:00+00:00" },
                weekly: { label: "Weekly", usedPercent: 31.0, resetsAt: "2026-12-17T19:00:00+00:00" },
                extraLimits: [
                    { label: "Opus 5h", usedPercent: 8.0, resetsAt: "2026-12-13T02:22:00+00:00" }
                ]
            },
            {
                id: "codex",
                name: "Codex",
                shortLabel: "CX",
                plan: "Plus",
                status: "ok",
                statusText: "",
                helpText: "",
                stale: false,
                fetchedAtMs: 1797112800000,
                fiveHour: { label: "5-hour", usedPercent: 76.0, resetsAt: "2026-12-12T23:45:00+00:00" },
                weekly: { label: "Weekly", usedPercent: 92.0, resetsAt: "2026-12-16T10:00:00+00:00" },
                extraLimits: []
            },
            {
                id: "agy",
                name: "AGY",
                shortLabel: "AG",
                plan: "Gemini",
                status: "stale",
                statusText: "Showing cached usage",
                helpText: "Last refresh timed out; retrying automatically.",
                stale: true,
                fetchedAtMs: 1797112200000,
                fiveHour: { label: "5-hour", usedPercent: 42.0, resetsAt: "2026-12-13T01:10:00+00:00" },
                weekly: { label: "Weekly", usedPercent: 55.0, resetsAt: "2026-12-18T22:00:00+00:00" },
                extraLimits: [
                    { label: "Claude/GPT 5h", usedPercent: 18.0, resetsAt: "" }
                ]
            },
            {
                id: "opencode-go",
                name: "OpenCode Go",
                shortLabel: "GO",
                plan: "Go",
                status: "ok",
                statusText: "",
                helpText: "",
                stale: false,
                fetchedAtMs: 1797112800000,
                fiveHour: { label: "5-hour", usedPercent: 22.0, resetsAt: "2026-12-13T04:00:00+00:00" },
                weekly: { label: "Weekly", usedPercent: 41.0, resetsAt: "2026-12-18T00:00:00+00:00" },
                extraLimits: [
                    { label: "Monthly", usedPercent: 19.0, resetsAt: "2027-01-27T00:57:42+00:00" }
                ]
            }
        ]
    })

    property string pinnedId: "claude"

    Rectangle {
        anchors.fill: parent
        color: Kirigami.Theme.backgroundColor
    }

    UsageStore {
        id: usageStore
        mockData: win.useLive ? null : win.samplePayload
    }

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: 12
        spacing: 10

        // Panel strip: "all" mode at 44px
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            color: Qt.darker(Kirigami.Theme.backgroundColor, 1.15)
            radius: Kirigami.Units.cornerRadius

            Row {
                anchors.fill: parent
                anchors.margins: 3
                spacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: usageStore.providers
                    delegate: ProviderTile {
                        required property var modelData
                        width: implicitWidth
                        height: parent.height
                        provider: modelData
                        store: usageStore
                        singleMode: false
                        barMetric: "both"
                    }
                }
            }
        }

        // Panel strip: "all" mode at 28px (thin panel)
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 28
            color: Qt.darker(Kirigami.Theme.backgroundColor, 1.15)
            radius: Kirigami.Units.cornerRadius

            Row {
                anchors.fill: parent
                anchors.margins: 2
                spacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: usageStore.providers
                    delegate: ProviderTile {
                        required property var modelData
                        width: implicitWidth
                        height: parent.height
                        provider: modelData
                        store: usageStore
                        singleMode: false
                        barMetric: "both"
                    }
                }
            }
        }

        // Panel strip: "single" mode at 44px
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            color: Qt.darker(Kirigami.Theme.backgroundColor, 1.15)
            radius: Kirigami.Units.cornerRadius

            Row {
                anchors.fill: parent
                anchors.margins: 3
                spacing: Kirigami.Units.smallSpacing

                ProviderTile {
                    visible: usageStore.providers.length > 0
                    width: implicitWidth
                    height: parent.height
                    provider: {
                        for (let i = 0; i < usageStore.providers.length; ++i) {
                            if (usageStore.providers[i].id === win.pinnedId)
                                return usageStore.providers[i]
                        }
                        return usageStore.providers.length > 0 ? usageStore.providers[0] : null
                    }
                    store: usageStore
                    singleMode: true
                    barMetric: "both"
                }
            }
        }

        // Popup cards preview
        Repeater {
            model: usageStore.providers
            delegate: ProviderCard {
                required property var modelData
                Layout.fillWidth: true
                provider: modelData
                store: usageStore
                isPinned: modelData.id === win.pinnedId
                onPinToggled: id => { win.pinnedId = (win.pinnedId === id ? "" : id) }
            }
        }

        Item { Layout.fillHeight: true }
    }

    Timer {
        interval: win.useLive ? 4000 : 600
        running: win.outPath !== ""
        onTriggered: {
            win.contentItem.grabToImage(result => {
                result.saveToFile(win.outPath)
                Qt.quit()
            })
        }
    }
}
