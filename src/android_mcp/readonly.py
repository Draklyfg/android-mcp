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

_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9._\-/:+=,@]+$")
_PROP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")
_ABS_PATH = re.compile(r"^/[A-Za-z0-9._\-/]*$")

_PS_FLAGS = {"-A", "-e", "-ef", "-a"}


def validate_readonly_command(command: str) -> list[str]:
    """Return the token list for an allowed read-only command.

    Raises ValueError with a reason for anything not on the allowlist.
    """
    if not command or not command.strip():
        raise ValueError("empty command")
    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        raise ValueError(f"could not parse command: {exc}") from None
    if not tokens:
        raise ValueError("empty command")
    for tok in tokens:
        if not _SAFE_TOKEN.match(tok):
            raise ValueError(f"unsafe token in command: {tok!r}")

    head, rest = tokens[0], tokens[1:]

    if head == "getprop":
        if len(rest) > 1:
            raise ValueError("getprop takes at most one property name")
        if rest and not _PROP_NAME.match(rest[0]):
            raise ValueError(f"invalid property name: {rest[0]!r}")
        return tokens

    if head == "dumpsys":
        if rest != ["battery"]:
            raise ValueError("only 'dumpsys battery' is allowed")
        return tokens

    if head == "df":
        if len(rest) > 1:
            raise ValueError("df takes at most one path")
        if rest and not _ABS_PATH.match(rest[0]):
            raise ValueError(f"invalid path for df: {rest[0]!r}")
        return tokens

    if head == "ps":
        for tok in rest:
            if tok not in _PS_FLAGS:
                raise ValueError(f"ps flag not allowed: {tok!r}")
        return tokens

    raise ValueError(
        f"command not on the read-only allowlist: {head!r} "
        "(allowed: getprop, dumpsys battery, df, ps)"
    )
