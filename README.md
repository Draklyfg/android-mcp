# android-mcp

[![CI](https://github.com/Draklyfg/android-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Draklyfg/android-mcp/actions/workflows/ci.yml)

**English** | [简体中文](README.zh-CN.md)

An [MCP](https://modelcontextprotocol.io) (Model Context Protocol) server
that lets an AI client operate Android devices over ADB — list devices,
inspect the screen, read the UI hierarchy, tap and swipe, type text, manage
apps, and pull logs.

The server talks to devices through the standard `adb` binary from Android
platform-tools. It never builds shell strings: every adb invocation is an
argument list with a timeout and bounded output, and commands that target a
device always carry an explicit serial when more than one device is present.

## Requirements

- Python 3.11+
- Android platform-tools (`adb`) on your PATH, or pointed to by the
  `ADB_PATH` environment variable
- A device or emulator with USB debugging enabled

## Install

```bash
pip install .
```

For development:

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Run

```bash
android-mcp            # console script
python -m android_mcp  # equivalent
```

The server speaks MCP over stdio. Example client configuration (for an MCP
client that launches servers as subprocesses):

```json
{
  "mcpServers": {
    "android": {
      "command": "android-mcp",
      "env": { "ADB_PATH": "/path/to/platform-tools/adb" }
    }
  }
}
```

## Tools

| Tool | Description |
| --- | --- |
| `list_devices` | Devices visible to adb, with state and model. Returns an empty list plus an error message instead of failing when adb is missing. |
| `get_device_info` | Model, manufacturer, Android version, SDK, build id, battery level. |
| `screenshot` | Current screen as a PNG image. |
| `dump_ui_tree` | UI hierarchy as a compact text tree (class, text, id, bounds, `[clickable]` and other flags). |
| `tap` | Tap at pixel coordinates. |
| `swipe` | Swipe between two points with a duration. |
| `press_key` | Key by name (`HOME`, `BACK`, `ENTER`, `POWER`, `DPAD_UP`, ...) or numeric keycode. |
| `input_text` | Type text into the focused field, exactly as given (percent signs included). Control characters such as newlines and tabs are not supported. |
| `launch_app` | Launch an app by package name. |
| `list_packages` | Installed packages, optionally third-party only. |
| `install_apk` | Install a local APK (`adb install -r`). |
| `uninstall_package` | Uninstall by package name. |
| `logcat` | Last N log lines (1–1000), with optional substring filter. |
| `shell_readonly` | One read-only command from a strict allowlist: `getprop [name]`, `dumpsys battery`, `df [path]`, `ps [-A\|-e\|-ef\|-a]`. Commands longer than 512 characters, and everything else not on the allowlist, are rejected before they reach the device. |

Most tools accept an optional `serial`. When exactly one usable device is
attached it is selected automatically; with several, the serial is required
so commands are never ambiguous.

## Safety notes

- `shell_readonly` is the only free-form command surface, and it is
  deliberately tiny: tokens are character-checked (no shell metacharacters)
  and arguments are constrained per command.
- Package names for launch/uninstall are validated against the standard
  package-name grammar.
- Text input is typed literally: spaces go through the Android `%s`
  encoding, percent signs are passed through as-is (AOSP does not treat
  `%%` as an escape), and a literal `%s` in the text is split across
  two `input text` calls so it is not mistaken for a space. Control
  characters (newlines, tabs) are rejected because `input text` has no
  encoding for them.
- All adb calls have timeouts (30 s default, longer for installs).
  Output is capped while it streams in — 4 MiB for ordinary commands,
  32 MiB for screenshots — and the process is stopped as soon as a
  stream passes its cap, so a runaway command cannot fill memory.
- Screenshots are checked for completeness (PNG signature plus the
  final IEND chunk); a truncated capture is an error, not an image.
- UI dumps use a unique temporary file per call on the device, so
  concurrent dumps cannot overwrite or delete each other's output.

## Development

```bash
.venv/bin/python -m pytest
```

The test suite needs no real device: it runs against a fake `adb`
executable (`tests/fake_adb.py`) that serves canned devices, properties,
screenshots, UI dumps, and logs, and it includes an end-to-end test that
spawns the server over stdio and calls its tools through a real MCP client.

## License

MIT — see [LICENSE](LICENSE).
