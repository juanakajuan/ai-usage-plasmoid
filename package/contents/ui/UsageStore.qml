import QtQuick
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasma5support as Plasma5Support

Item {
    id: store

    property int refreshInterval: 120
    property var mockData: null

    property var providers: []
    property bool loading: false
    property string lastUpdated: ""
    property string errorText: ""

    readonly property string scriptPath: Qt.resolvedUrl("../scripts/collect_usage.py").toString().replace(/^file:\/\//, "")

    function formatPercent(val) {
        if (val === null || val === undefined || isNaN(Number(val)))
            return "--"
        return Math.round(Number(val)) + "%"
    }

    function remainingPercent(pct) {
        if (pct === null || pct === undefined || isNaN(Number(pct)))
            return null
        return Math.max(0, Math.min(100, 100 - Number(pct)))
    }

    function formatRemaining(pct) {
        return formatPercent(remainingPercent(pct))
    }

    function formatRemainingLabel(pct) {
        const text = formatRemaining(pct)
        return text === "--" ? text : (text + " left")
    }

    function clampFraction(pct) {
        if (pct === null || pct === undefined || isNaN(Number(pct)))
            return 0
        return Math.max(0, Math.min(1, Number(pct) / 100))
    }

    function referenceNowMs() {
        if (store.mockData && store.mockData.updatedAt) {
            const parsed = Date.parse(store.mockData.updatedAt)
            if (!isNaN(parsed))
                return parsed
        }
        return Date.now()
    }

    function formatReset(isoStr) {
        if (!isoStr)
            return ""
        const targetMs = Date.parse(isoStr)
        if (isNaN(targetMs))
            return ""
        const diffMs = targetMs - referenceNowMs()
        if (diffMs <= 0)
            return ""
        const totalMin = Math.floor(diffMs / 60000)
        if (totalMin < 1)
            return "<1m"
        const days = Math.floor(totalMin / 1440)
        const hours = Math.floor((totalMin % 1440) / 60)
        const mins = totalMin % 60
        if (days > 0)
            return hours > 0 ? (days + "d " + hours + "h") : (days + "d")
        if (hours > 0)
            return mins > 0 ? (hours + "h " + mins + "m") : (hours + "h")
        return mins + "m"
    }

    function meterColor(pct) {
        if (pct === null || pct === undefined || isNaN(Number(pct)))
            return Kirigami.Theme.disabledTextColor
        const n = Number(pct)
        if (n >= 90)
            return Kirigami.Theme.negativeTextColor
        if (n >= 70)
            return Kirigami.Theme.neutralTextColor
        return Kirigami.Theme.highlightColor
    }

    function providerHighest(p) {
        if (!p)
            return 0
        const five = (p.fiveHour && p.fiveHour.usedPercent !== null && p.fiveHour.usedPercent !== undefined)
            ? Number(p.fiveHour.usedPercent) : -1
        const week = (p.weekly && p.weekly.usedPercent !== null && p.weekly.usedPercent !== undefined)
            ? Number(p.weekly.usedPercent) : -1
        return Math.max(0, five, week)
    }

    function formatUpdated(isoStr) {
        if (!isoStr)
            return ""
        const d = new Date(isoStr)
        if (isNaN(d.getTime()))
            return ""
        return Qt.formatTime(d, "HH:mm")
    }

    function applyPayload(payload) {
        if (!payload || typeof payload !== "object") {
            store.errorText = "Invalid usage payload"
            return
        }
        store.providers = (payload.providers && payload.providers.length !== undefined) ? payload.providers : []
        store.lastUpdated = formatUpdated(payload.updatedAt)
        store.errorText = ""
    }

    function refresh(force) {
        if (store.mockData !== null) {
            applyPayload(store.mockData)
            return
        }
        if (store.loading)
            return
        const quoted = "'" + store.scriptPath.replace(/'/g, "'\\''") + "'"
        const cmd = "python3 " + quoted + (force ? " --force" : "")
        store.loading = true
        executable.connectSource(cmd)
    }

    onMockDataChanged: {
        if (store.mockData !== null)
            applyPayload(store.mockData)
    }

    Component.onCompleted: {
        if (store.mockData !== null)
            applyPayload(store.mockData)
    }

    Plasma5Support.DataSource {
        id: executable
        engine: "executable"
        connectedSources: []

        onNewData: (sourceName, data) => {
            disconnectSource(sourceName)
            store.loading = false

            const exitCode = data["exit code"]
            const stdout = (data["stdout"] || "").trim()
            const stderr = (data["stderr"] || "").trim()

            if (exitCode !== 0 && stdout.length === 0) {
                store.errorText = stderr.length > 0 ? stderr : ("Collector exited with code " + exitCode)
                return
            }

            try {
                const parsed = JSON.parse(stdout)
                store.applyPayload(parsed)
            } catch (e) {
                store.errorText = "Failed to parse collector output"
            }
        }
    }

    Timer {
        id: pollTimer
        interval: Math.max(30, store.refreshInterval) * 1000
        repeat: true
        running: store.mockData === null
        triggeredOnStart: true
        onTriggered: store.refresh(false)
    }
}
