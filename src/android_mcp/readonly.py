"""Allowlist validation for the read-only shell tool.

The tool accepts a command string for convenience, but it is validated
strictly and executed as an argument list:

* the command must be one of a small set of read-only forms,
* every token must consist of safe characters only (no shell
  metacharacters, since the device shell re-parses ``adb shell`` input),
* arguments are constrained per command.

Anything else raises ValueError.
"""

from __future__ import annotations

import re
import shlex

# \Z, not $: $ also matches just before a trailing newline.
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9._\-/:+=,@]+\Z")
_PROP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*\Z")
_ABS_PATH = re.compile(r"^/[A-Za-z0-9._\-/]*\Z")

_PS_FLAGS = {"-A", "-e", "-ef", "-a"}

# Every allowed command is short (the longest legitimate form is
# "df /some/path"). Capping the length before parsing keeps shlex —
# whose cost grows much faster than linearly on adversarial input —
# away from huge strings, and rejects nonsense early.
MAX_COMMAND_LENGTH = 512


def _short(token: str, limit: int = 80) -> str:
    """Bound a token echoed back in an error message."""
    if len(token) <= limit:
        return token
    return f"{token[:limit]}... [{len(token) - limit} more characters]"


def validate_readonly_command(command: str) -> list[str]:
    """Return the token list for an allowed read-only command.

    Raises ValueError with a reason for anything not on the allowlist.
    """
    if not command:
        raise ValueError("empty command")
    if len(command) > MAX_COMMAND_LENGTH:
        raise ValueError(
            f"command too long ({len(command)} characters; "
            f"the read-only allowlist accepts at most "
            f"{MAX_COMMAND_LENGTH})"
        )
    if not command.strip():
        raise ValueError("empty command")
    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        raise ValueError(f"could not parse command: {exc}") from None
    if not tokens:
        raise ValueError("empty command")
    for tok in tokens:
        if not _SAFE_TOKEN.match(tok):
            raise ValueError(f"unsafe token in command: {_short(tok)!r}")

    head, rest = tokens[0], tokens[1:]

    if head == "getprop":
        if len(rest) > 1:
            raise ValueError("getprop takes at most one property name")
        if rest and not _PROP_NAME.match(rest[0]):
            raise ValueError(f"invalid property name: {_short(rest[0])!r}")
        return tokens

    if head == "dumpsys":
        if rest != ["battery"]:
            raise ValueError("only 'dumpsys battery' is allowed")
        return tokens

    if head == "df":
        if len(rest) > 1:
            raise ValueError("df takes at most one path")
        if rest and not _ABS_PATH.match(rest[0]):
            raise ValueError(f"invalid path for df: {_short(rest[0])!r}")
        return tokens

    if head == "ps":
        for tok in rest:
            if tok not in _PS_FLAGS:
                raise ValueError(f"ps flag not allowed: {_short(tok)!r}")
        return tokens

    raise ValueError(
        f"command not on the read-only allowlist: {_short(head)!r} "
        "(allowed: getprop, dumpsys battery, df, ps)"
    )
