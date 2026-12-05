import pytest

from android_mcp.readonly import validate_readonly_command

ACCEPT = [
    ("getprop", ["getprop"]),
    ("getprop ro.product.model", ["getprop", "ro.product.model"]),
    ("dumpsys battery", ["dumpsys", "battery"]),
    ("df", ["df"]),
    ("df /data", ["df", "/data"]),
    ("ps", ["ps"]),
    ("ps -A", ["ps", "-A"]),
    ("ps -e", ["ps", "-e"]),
]

REJECT = [
    "",
    "   ",
    "rm -rf /",
    "cat /etc/passwd",
    "dumpsys activity",
    "dumpsys battery extra",
    "getprop a b",
    "getprop; rm -rf /",
    "getprop $(id)",
    "getprop `id`",
    "df /data && id",
    "df relative/path",
    "ps aux",
    "ps -A | grep x",
    "input tap 1 2",
    "settings get global adb_enabled",
    "getprop ro.product.model > /tmp/x",
    "su",
    "reboot",
]


@pytest.mark.parametrize("command,expected", ACCEPT)
def test_accept(command, expected):
    assert validate_readonly_command(command) == expected


@pytest.mark.parametrize("command", REJECT)
def test_reject(command):
    with pytest.raises(ValueError):
        validate_readonly_command(command)
