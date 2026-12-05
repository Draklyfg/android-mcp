# Contributing

**English** | [简体中文](CONTRIBUTING.zh-CN.md)

Thanks for taking a look. This is a small project and the process is
correspondingly light: set up, make the change, run the tests, open a PR.

## Dev setup

You need Python 3.11+. You do not need a real Android device for the test
suite.

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

If you want to try the server against a real device or emulator, install
Android platform-tools and make sure `adb` is on your PATH (or set
`ADB_PATH` to the binary).

## Running the tests

```bash
.venv/bin/python -m pytest
```

All 52 tests should pass before you open a PR. The suite runs against a
fake `adb` executable (`tests/fake_adb.py`) that serves canned devices,
properties, screenshots, UI dumps and logs, so a failure usually means a
real behaviour change, not a missing phone. There is also an end-to-end
test that spawns the server over stdio and calls its tools through a real
MCP client — if you touch the tool surface, that is the test that will
notice.

## What a good PR looks like

- One change per PR. A new tool, a bug fix, a docs fix — not all three.
- New tools and behaviour changes come with tests. If you add a tool,
  extend the fake `adb` to cover what it calls and add an entry to the
  tools table in the README.
- Say what you tested against: fake adb only, an emulator, or a physical
  device (model and Android version help).
- Keep the diff boring. No drive-by reformatting of files you did not
  otherwise need to touch.

## Code style

- Plain Python, standard library plus the `mcp` SDK. New runtime
  dependencies need a good reason in the PR description.
- adb is only ever invoked with argument lists, never with shell strings,
  and every call goes through the wrapper in `adb.py` so it gets a
  timeout and the output cap. Do not call `adb` directly from tool code.
- Anything that targets a device takes an explicit serial once more than
  one device is present. Ambiguity here is a bug, not a convenience.
- The `shell_readonly` allowlist is small on purpose. PRs that widen it
  need to argue why the new command is read-only and safe; expect that
  conversation to be the bulk of the review.
- Match the error style of the existing code: tool functions return
  clear, short error strings a client can show to a user, rather than
  tracebacks.
