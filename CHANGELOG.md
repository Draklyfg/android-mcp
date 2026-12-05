# Changelog

**English** | [简体中文](CHANGELOG.zh-CN.md)

All notable changes to this project are documented here. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
project follows [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-05

Initial release.

### Added

- MCP server over stdio, built on the official `mcp` Python SDK. Runs as
  the `android-mcp` console script or `python -m android_mcp`.
- Device tools: `list_devices` and `get_device_info` (model, manufacturer,
  Android version, SDK level, build id, battery level). `list_devices`
  returns an empty list with an explanatory error instead of crashing when
  the `adb` binary is missing.
- Screen tools: `screenshot` returns the current screen as a PNG image;
  `dump_ui_tree` renders the uiautomator hierarchy as a compact text tree
  with short class and resource-id names, bounds, and flags such as
  `[clickable]` and `[disabled]`, capped at 500 nodes.
- Input tools: `tap`, `swipe`, `press_key` (by name or numeric keycode),
  and `input_text` with shell metacharacters escaped, spaces encoded as
  `%s`, and newlines rejected.
- App tools: `launch_app`, `list_packages` (optionally third-party only),
  `install_apk`, and `uninstall_package`. Package names are validated
  before they reach the device.
- `logcat` returning the last 1–1000 lines, with an optional substring
  filter.
- `shell_readonly`, a deliberately small read-only command surface. The
  allowlist is `getprop [name]`, `dumpsys battery`, `df [path]`, and
  `ps [-A|-e]`; every token is character-checked and anything else is
  rejected before it reaches the device.
- ADB wrapper that only ever builds argument lists, never shell strings.
  Every call has a timeout (30 s by default, 60 s for screenshots and
  logcat, 180 s for installs) and captured output is capped at 4 MiB.
  When more than one usable device is attached, an explicit serial is
  required so a command can never land on the wrong device.
- Test suite (52 tests) that runs without a real device against a fake
  `adb` executable, including an end-to-end test that spawns the server
  over stdio and drives it with a real MCP client.
