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
    ("ps -ef", ["ps", "-ef"]),
    ("ps -a", ["ps", "-a"]),
    # A long but legitimate df path stays under the length cap.
    ("df /" + "a" * 400, ["df", "/" + "a" * 400]),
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


def test_overlong_command_rejected_before_parsing():
    # Far beyond any legitimate allowlisted command; must be refused
    # by length, quickly, without echoing the input back.
    command = "getprop " + "a" * 100000
    with pytest.raises(ValueError, match="too long") as excinfo:
        validate_readonly_command(command)
    assert len(str(excinfo.value)) < 200
    with pytest.raises(ValueError, match="too long"):
        validate_readonly_command("x" * 513)


def test_command_at_length_limit_still_validated_normally():
    # Exactly at the cap the command is parsed and judged on content.
    command = "df /" + "a" * 508
    assert len(command) == 512
    assert validate_readonly_command(command) == ["df", "/" + "a" * 508]


def test_token_with_trailing_newline_rejected():
    # Quoting smuggles a newline into one token; the token patterns
    # must not let it through via $-before-newline matching.
    with pytest.raises(ValueError):
        validate_readonly_command('getprop "ro.product.model\n"')
    with pytest.raises(ValueError):
        validate_readonly_command('df "/data\n"')


def test_rejected_token_echo_is_bounded():
    with pytest.raises(ValueError) as excinfo:
        validate_readonly_command("ps " + "z" * 400)
    assert len(str(excinfo.value)) < 200
