"""MCP server exposing Android device control over ADB.

Run with ``android-mcp`` or ``python -m android_mcp``. The server speaks
MCP over stdio. Set ADB_PATH to point at a specific adb binary.
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP, Image

from .adb import MAX_KEYCODE, AdbClient, AdbError, shorten_for_message
from .readonly import validate_readonly_command
from .uitree import parse_ui_tree

mcp = FastMCP("android-mcp")

_client: AdbClient | None = None


def get_client() -> AdbClient:
    global _client
    if _client is None:
        _client = AdbClient()
    return _client


def _fail(exc: Exception) -> RuntimeError:
    return RuntimeError(str(exc))


KEYCODES = {
    "HOME": 3,
    "BACK": 4,
    "CALL": 5,
    "ENDCALL": 6,
    "DPAD_UP": 19,
    "DPAD_DOWN": 20,
    "DPAD_LEFT": 21,
    "DPAD_RIGHT": 22,
    "DPAD_CENTER": 23,
    "VOLUME_UP": 24,
    "VOLUME_DOWN": 25,
    "POWER": 26,
    "CAMERA": 27,
    "TAB": 61,
    "ENTER": 66,
    "DEL": 67,
    "MENU": 82,
    "APP_SWITCH": 187,
}


@mcp.tool()
def list_devices() -> dict:
    """List Android devices visible to adb, with connection state and model.

    Never fails hard: if adb is missing or errors, the result carries an
    empty device list plus an "error" message explaining what happened.
    """
    try:
        devices = get_client().devices()
        return {"devices": [d.to_dict() for d in devices], "error": None}
    except AdbError as exc:
        return {"devices": [], "error": str(exc)}


@mcp.tool()
def get_device_info(serial: str | None = None) -> dict:
    """Get model, manufacturer, Android version, build and battery level.

    With several devices attached, pass the serial from list_devices.
    """
    try:
        return get_client().device_info(serial)
    except AdbError as exc:
        raise _fail(exc) from None


@mcp.tool()
def screenshot(serial: str | None = None) -> Image:
    """Capture the device screen and return it as a PNG image."""
    try:
        data = get_client().screenshot_png(serial)
    except AdbError as exc:
        raise _fail(exc) from None
    return Image(data=data, format="png")


@mcp.tool()
def dump_ui_tree(serial: str | None = None) -> str:
    """Dump the current UI hierarchy as a compact text tree.

    Each line shows the widget class, text/description, resource id,
    bounds, and interaction flags such as [clickable].
    """
    try:
        xml = get_client().dump_ui_xml(serial)
        return parse_ui_tree(xml)
    except (AdbError, ValueError) as exc:
        raise _fail(exc) from None


@mcp.tool()
def tap(x: int, y: int, serial: str | None = None) -> str:
    """Tap at pixel coordinates (x, y)."""
    try:
        get_client().tap(serial, x, y)
    except AdbError as exc:
        raise _fail(exc) from None
    return f"tapped ({x}, {y})"


@mcp.tool()
def swipe(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    duration_ms: int = 300,
    serial: str | None = None,
) -> str:
    """Swipe from (x1, y1) to (x2, y2) over duration_ms milliseconds.
    A negative duration is treated as 0."""
    # Report the duration actually sent to the device: the client
    # clamps negatives to 0, and the receipt must not claim otherwise.
    effective_duration = max(0, duration_ms)
    try:
        get_client().swipe(serial, x1, y1, x2, y2, effective_duration)
    except AdbError as exc:
        raise _fail(exc) from None
    return f"swiped ({x1}, {y1}) -> ({x2}, {y2}) in {effective_duration}ms"


@mcp.tool()
def press_key(key: str, serial: str | None = None) -> str:
    """Press a key: a name (HOME, BACK, ENTER, POWER, DPAD_UP, ...) or a
    numeric Android keycode."""
    name = key.strip().upper()
    if name in KEYCODES:
        code = KEYCODES[name]
    elif name.isascii() and name.isdigit() and len(name) <= len(str(MAX_KEYCODE)):
        # ASCII digits only, and short enough to be a plausible
        # keycode: str.isdigit() alone also accepts characters like
        # "²" that int() then rejects, and an unbounded digit string
        # would hit int()'s conversion limit — both must surface as
        # this readable error, not a traceback.
        code = int(name)
        if code > MAX_KEYCODE:
            raise RuntimeError(
                f"keycode out of range (0-{MAX_KEYCODE}): {code}"
            )
    else:
        raise RuntimeError(
            f"unknown key {shorten_for_message(key, 80)!r}; "
            "use a name like HOME/BACK/ENTER or a numeric keycode"
        )
    try:
        get_client().press_key(serial, code)
    except AdbError as exc:
        raise _fail(exc) from None
    return f"pressed {name} ({code})"


@mcp.tool()
def input_text(text: str, serial: str | None = None) -> str:
    """Type text into the focused field, exactly as given (including
    percent signs). Empty text is a no-op. Control characters such as
    newlines and tabs are not supported by the Android `input text`
    command."""
    try:
        get_client().input_text(serial, text)
    except AdbError as exc:
        raise _fail(exc) from None
    return f"typed {len(text)} characters"


@mcp.tool()
def launch_app(package: str, serial: str | None = None) -> str:
    """Launch an installed app by package name, e.g. com.android.settings."""
    try:
        get_client().launch_app(serial, package)
    except AdbError as exc:
        raise _fail(exc) from None
    return f"launched {package}"


@mcp.tool()
def list_packages(third_party_only: bool = False, serial: str | None = None) -> list[str]:
    """List installed package names, optionally only third-party apps."""
    try:
        return get_client().list_packages(serial, third_party_only)
    except AdbError as exc:
        raise _fail(exc) from None


@mcp.tool()
def install_apk(path: str, serial: str | None = None) -> str:
    """Install (or reinstall with -r) a local APK file on the device."""
    try:
        return get_client().install_apk(serial, path)
    except AdbError as exc:
        raise _fail(exc) from None


@mcp.tool()
def uninstall_package(package: str, serial: str | None = None) -> str:
    """Uninstall an app by package name."""
    try:
        return get_client().uninstall_package(serial, package)
    except AdbError as exc:
        raise _fail(exc) from None


@mcp.tool()
def logcat(lines: int = 200, filter_text: str | None = None, serial: str | None = None) -> str:
    """Return the last N logcat lines (1-1000), optionally only lines
    containing filter_text."""
    try:
        return get_client().logcat(serial, lines, filter_text)
    except AdbError as exc:
        raise _fail(exc) from None


@mcp.tool()
def shell_readonly(command: str, serial: str | None = None) -> str:
    """Run one read-only device command from a small allowlist:
    `getprop [name]`, `dumpsys battery`, `df [path]`,
    `ps [-A|-e|-ef|-a]`. Commands longer than 512 characters, and
    anything else not on the allowlist, are rejected before they
    reach the device.
    """
    try:
        tokens = validate_readonly_command(command)
    except ValueError as exc:
        raise _fail(exc) from None
    try:
        return get_client().shell(serial, tokens)
    except AdbError as exc:
        raise _fail(exc) from None


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
