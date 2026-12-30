# AI Usage Plasmoid

A native KDE Plasma 6 panel widget that monitors 5-hour and weekly AI usage limits for Claude Code, Codex, AGY, and OpenCode Go.

## Features

- Auto-detects installed providers (Claude Code, Codex, AGY, OpenCode Go) and hides uninstalled ones.
- Three panel display modes: all detected providers, a single pinned provider, or icon + highest percentage.
- Middle-click the panel widget to cycle display modes and pinned providers.
- Click to open a native Plasma popup with 5-hour and weekly progress meters, reset countdowns, model/extra limits, quick pinning, and manual refresh.
- Uses `Kirigami.Theme` semantic colors throughout for native light and dark Plasma themes.

## Requirements

- KDE Plasma 6
- Python 3 (for `package/contents/scripts/collect_usage.py`)

## Install

```bash
kpackagetool6 -t Plasma/Applet -i package
```

Right-click a Plasma panel, select **Add Widgets**, and search for **AI Usage**.

## Update

```bash
kpackagetool6 -t Plasma/Applet -u package
systemctl --user restart plasma-plasmashell
```

## Uninstall

```bash
kpackagetool6 -t Plasma/Applet -r com.juanix.aiusage
```

## Settings

Right-click the widget and select **Configure AI Usage**:

- **Panel display**: All detected providers, Single pinned provider, or Icon + highest %.
- **Pinned provider**: First detected, Claude, Codex, AGY, or OpenCode Go (used in Single mode).
- **Panel metric**: 5-hour & weekly, Highest %, 5-hour only, or Weekly only.
- **Refresh interval**: 30 to 600 seconds (default 120 s).
- **Providers**: Show or hide individual providers.

## Preview and Testing

`test/Harness.qml` renders the panel strips (44 px and 28 px heights, all and single modes) and popup cards outside `plasmashell`:

```bash
qml6 test/Harness.qml
```

Save a screenshot and exit:

```bash
qml6 test/Harness.qml -- /tmp/ai-usage-test.png
```

Pass `--live` to run against the live collector script instead of sample data:

```bash
qml6 test/Harness.qml -- --live
```

## License

GPL-2.0-or-later.
