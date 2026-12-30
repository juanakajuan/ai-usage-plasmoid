import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    id: cfgPage

    property string cfg_displayMode
    property string cfg_pinnedProvider
    property string cfg_barMetric
    property int cfg_refreshInterval
    property string cfg_hiddenProviders

    readonly property var displayModes: [
        { value: "all", text: i18n("All detected providers") },
        { value: "single", text: i18n("Single pinned provider") }
    ]

    readonly property var providerChoices: [
        { value: "", text: i18n("First detected") },
        { value: "claude", text: i18n("Claude") },
        { value: "codex", text: i18n("Codex") },
        { value: "agy", text: i18n("AGY") },
        { value: "opencode-go", text: i18n("OpenCode Go") }
    ]

    readonly property var barMetrics: [
        { value: "both", text: i18n("5-hour & weekly") },
        { value: "highest", text: i18n("Highest %") },
        { value: "fiveHour", text: i18n("5-hour only") },
        { value: "weekly", text: i18n("Weekly only") }
    ]

    function isProviderVisible(id) {
        const hidden = (cfg_hiddenProviders || "").split(",").map(s => s.trim()).filter(s => s.length > 0)
        return hidden.indexOf(id) === -1
    }

    function setProviderVisible(id, visible) {
        const hidden = (cfg_hiddenProviders || "").split(",").map(s => s.trim()).filter(s => s.length > 0)
        const idx = hidden.indexOf(id)
        if (visible && idx !== -1)
            hidden.splice(idx, 1)
        else if (!visible && idx === -1)
            hidden.push(id)
        cfg_hiddenProviders = hidden.join(",")
    }

    Kirigami.FormLayout {
        QQC2.ComboBox {
            Kirigami.FormData.label: i18n("Panel display:")
            model: cfgPage.displayModes
            textRole: "text"
            valueRole: "value"
            currentIndex: Math.max(0, cfgPage.displayModes.findIndex(m => m.value === cfg_displayMode))
            onActivated: cfg_displayMode = currentValue
        }

        QQC2.ComboBox {
            Kirigami.FormData.label: i18n("Pinned provider:")
            enabled: cfg_displayMode === "single"
            model: cfgPage.providerChoices
            textRole: "text"
            valueRole: "value"
            currentIndex: Math.max(0, cfgPage.providerChoices.findIndex(p => p.value === cfg_pinnedProvider))
            onActivated: cfg_pinnedProvider = currentValue
        }

        QQC2.ComboBox {
            Kirigami.FormData.label: i18n("Panel metric:")
            model: cfgPage.barMetrics
            textRole: "text"
            valueRole: "value"
            currentIndex: Math.max(0, cfgPage.barMetrics.findIndex(m => m.value === cfg_barMetric))
            onActivated: cfg_barMetric = currentValue
        }

        QQC2.SpinBox {
            Kirigami.FormData.label: i18n("Refresh interval:")
            from: 30
            to: 600
            stepSize: 15
            value: cfg_refreshInterval
            textFromValue: (val) => i18n("%1 s", val)
            valueFromText: (text) => parseInt(text, 10)
            onValueModified: cfg_refreshInterval = value
        }

        QQC2.CheckBox {
            Kirigami.FormData.label: i18n("Providers:")
            text: i18n("Claude")
            checked: cfgPage.isProviderVisible("claude")
            onToggled: cfgPage.setProviderVisible("claude", checked)
        }

        QQC2.CheckBox {
            text: i18n("Codex")
            checked: cfgPage.isProviderVisible("codex")
            onToggled: cfgPage.setProviderVisible("codex", checked)
        }

        QQC2.CheckBox {
            text: i18n("AGY")
            checked: cfgPage.isProviderVisible("agy")
            onToggled: cfgPage.setProviderVisible("agy", checked)
        }

        QQC2.CheckBox {
            text: i18n("OpenCode Go")
            checked: cfgPage.isProviderVisible("opencode-go")
            onToggled: cfgPage.setProviderVisible("opencode-go", checked)
        }
    }
}
