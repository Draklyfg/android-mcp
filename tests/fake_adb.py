#!/usr/bin/env python3
"""A fake `adb` executable used by the test suite.

Behaviour is controlled with the FAKE_ADB_MODE environment variable:

* (unset)  one authorised device + one unauthorised device
* multi    two authorised devices
* empty    no devices at all
* sleep    every command sleeps (for timeout tests)
* fail     device commands exit 1 with an error on stderr
* truncpng screencap returns a PNG cut in half
* noiend   screencap returns a PNG whose IEND chunk is missing
* bigpng   screencap returns a valid but largish PNG (for cap tests)
* spam     shell commands flood stdout with 8 MiB and exit 0
* spamerr  shell commands flood stderr with 8 MiB and exit 3;
           exec-out floods stderr with 8 MiB while returning a
           small valid stdout payload, and exits 0
* spamboth shell commands flood stdout and stderr with 8 MiB each
           and exit 0
* overflowhang shell commands write 2048 bytes, flush, then hang
           without closing stdout (cap must trip on the bytes already
           received, not wait for more)
* grandchild shell commands spawn a child that inherits stdout/stderr
           and sleeps, while the fake itself exits at once (the pipes
           stay open after the process is gone)
* sleepgrandchild like grandchild, but the fake also sleeps (timeout
           must kill the whole process group, child included)

For the grandchild modes, FAKE_ADB_CHILD_PID names a file the spawned
child's pid is written to, so tests can check it did not survive.

Setting FAKE_ADB_STATE to a directory makes `uiautomator dump`,
`cat` and `rm` operate on a tiny fake device filesystem rooted there
(keyed by file basename), so tests can observe which remote files a
call creates and removes. FAKE_ADB_RM_FAIL=1 makes `rm` fail;
FAKE_ADB_CAT_FAIL=1 makes `cat` fail.
"""

import base64
import os
import subprocess
import sys
import threading
import time

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

UI_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.example.app" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[0,0][1080,2400]">
    <node index="0" text="Hello" resource-id="com.example.app:id/title" class="android.widget.TextView" package="com.example.app" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[40,100][1040,220]" />
    <node index="1" text="OK" resource-id="com.example.app:id/ok" class="android.widget.Button" package="com.example.app" content-desc="Confirm button" checkable="false" checked="false" clickable="true" enabled="true" focusable="true" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[40,300][1040,420]" />
  </node>
</hierarchy>
"""

GETPROP_ALL = """[ro.product.model]: [Pixel 8]
[ro.product.manufacturer]: [Google]
[ro.product.brand]: [google]
[ro.product.device]: [husky]
[ro.build.version.release]: [14]
[ro.build.version.sdk]: [34]
[ro.build.id]: [UP1A.231005.007]
"""

PROPS = {
    "ro.product.model": "Pixel 8",
    "ro.product.manufacturer": "Google",
}

BATTERY = """Current Battery Service state:
  AC powered: false
  level: 87
  scale: 100
  status: 3
  temperature: 251
"""

PACKAGES = ["com.android.settings", "com.android.chrome", "com.example.app"]
THIRD_PARTY = ["com.example.app"]


def flood(stream, total: int, fill: bytes) -> threading.Thread:
    """Write ``total`` bytes to ``stream`` from a helper thread.

    Writing from a thread (and swallowing BrokenPipeError) keeps the
    fake alive when the reader stops the process or closes the pipe
    early: the flood's job is to exercise the client's cap, not to
    depend on the fake's pipe luck.
    """
    chunk = fill * 65536

    def write() -> None:
        remaining = total
        try:
            while remaining > 0:
                n = min(len(chunk), remaining)
                stream.buffer.write(chunk[:n])
                stream.buffer.flush()
                remaining -= n
        except (BrokenPipeError, OSError, ValueError):
            pass

    thread = threading.Thread(target=write, daemon=True)
    thread.start()
    return thread


def spawn_pipe_holding_child() -> None:
    """Spawn a sleeping child that inherits this process's stdout and
    stderr, so the pipes stay open after this process exits."""
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"]
    )
    pid_file = os.environ.get("FAKE_ADB_CHILD_PID")
    if pid_file:
        with open(pid_file, "w", encoding="utf-8") as fh:
            fh.write(str(child.pid))


def devices_output(mode: str) -> str:
    header = "List of devices attached\n"
    if mode == "empty":
        return header
    if mode == "multi":
        return header + (
            "emulator-5554\tdevice product:sdk_gphone model:Pixel_8 device:emu64a transport_id:1\n"
            "R5CR30ABCDE\tdevice product:husky model:Pixel_8_Pro device:husky transport_id:2\n"
        )
    return header + (
        "emulator-5554\tdevice product:sdk_gphone model:Pixel_8 device:emu64a transport_id:1\n"
        "R5CR30ABCDE\tunauthorized transport_id:2\n"
    )


def main(argv: list[str]) -> int:
    mode = os.environ.get("FAKE_ADB_MODE", "")
    if mode == "sleep":
        time.sleep(30)
        return 0

    args = list(argv)
    # strip a leading "-s SERIAL"
    if args[:1] == ["-s"]:
        args = args[2:]

    if args[:1] == ["devices"]:
        sys.stdout.write(devices_output(mode))
        return 0

    if mode == "fail":
        sys.stderr.write("error: device not found\n")
        return 1

    if args[:1] == ["exec-out"]:
        rest = args[1:]
        if mode == "spamerr":
            # Flood stderr while stdout carries a small valid payload:
            # the shared cap must trip on the stderr flood alone.
            err_thread = flood(sys.stderr, 8 * 1024 * 1024, b"e")
            if rest[:1] == ["screencap"]:
                sys.stdout.buffer.write(PNG_1X1)
                sys.stdout.buffer.flush()
            err_thread.join()
            return 0
        if rest[:1] == ["screencap"]:
            if mode == "truncpng":
                sys.stdout.buffer.write(PNG_1X1[: len(PNG_1X1) // 2])
                return 0
            if mode == "noiend":
                sys.stdout.buffer.write(PNG_1X1[:-12])  # drop the IEND chunk
                return 0
            if mode == "bigpng":
                iend = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
                sys.stdout.buffer.write(PNG_1X1[:-12] + b"\x00" * 8192 + iend)
                return 0
            sys.stdout.buffer.write(PNG_1X1)
            return 0
        if rest[:1] == ["cat"]:
            state = os.environ.get("FAKE_ADB_STATE")
            if state:
                if os.environ.get("FAKE_ADB_CAT_FAIL"):
                    sys.stderr.write("cat: No such file or directory\n")
                    return 1
                path = os.path.join(state, os.path.basename(rest[1]))
                try:
                    with open(path, "rb") as fh:
                        sys.stdout.buffer.write(fh.read())
                except FileNotFoundError:
                    sys.stderr.write("cat: No such file or directory\n")
                    return 1
                return 0
            sys.stdout.write(UI_XML)
            return 0
        return 0

    if args[:1] == ["logcat"]:
        n = 200
        if "-t" in args:
            n = int(args[args.index("-t") + 1])
        for i in range(n):
            print(f"01-01 00:00:00.000  1000  1000 D FakeTag: log line {i}")
        return 0

    if args[:1] == ["install"]:
        print("Success")
        return 0

    if args[:1] == ["uninstall"]:
        print("Success")
        return 0

    if args[:1] == ["shell"]:
        rest = args[1:]
        if mode == "overflowhang":
            sys.stdout.buffer.write(b"x" * 2048)
            sys.stdout.buffer.flush()
            time.sleep(30)
            return 0
        if mode == "grandchild":
            sys.stdout.write("partial output\n")
            sys.stdout.flush()
            spawn_pipe_holding_child()
            return 0
        if mode == "sleepgrandchild":
            spawn_pipe_holding_child()
            time.sleep(30)
            return 0
        if mode == "spam":
            flood(sys.stdout, 8 * 1024 * 1024, b"x").join()
            return 0
        if mode == "spamerr":
            print("some stdout", flush=True)
            flood(sys.stderr, 8 * 1024 * 1024, b"e").join()
            return 3
        if mode == "spamboth":
            out_thread = flood(sys.stdout, 8 * 1024 * 1024, b"x")
            err_thread = flood(sys.stderr, 8 * 1024 * 1024, b"e")
            out_thread.join()
            err_thread.join()
            return 0
        if rest[:1] == ["getprop"]:
            if len(rest) == 1:
                sys.stdout.write(GETPROP_ALL)
            else:
                print(PROPS.get(rest[1], ""))
            return 0
        if rest[:2] == ["dumpsys", "battery"]:
            sys.stdout.write(BATTERY)
            return 0
        if rest[:3] == ["pm", "list", "packages"]:
            pkgs = THIRD_PARTY if "-3" in rest else PACKAGES
            for p in pkgs:
                print(f"package:{p}")
            return 0
        if rest[:2] == ["uiautomator", "dump"]:
            state = os.environ.get("FAKE_ADB_STATE")
            if state:
                path = os.path.join(state, os.path.basename(rest[2]))
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(UI_XML)
                    fh.write(f"\n<!-- dumped to {rest[2]} -->\n")
            print(f"UI hierchary dumped to: {rest[2]}")
            return 0
        if rest[:1] == ["rm"]:
            if os.environ.get("FAKE_ADB_RM_FAIL"):
                sys.stderr.write("rm: permission denied\n")
                return 1
            state = os.environ.get("FAKE_ADB_STATE")
            if state:
                try:
                    os.unlink(os.path.join(state, os.path.basename(rest[-1])))
                except FileNotFoundError:
                    pass
            return 0
        if rest[:1] in (["input"], ["monkey"]):
            return 0
        if rest[:1] == ["df"]:
            print("Filesystem       1K-blocks     Used Available Use% Mounted on")
            print("/dev/block/dm-10  1000000   500000    500000  50% /")
            return 0
        if rest[:1] == ["ps"]:
            print("USER           PID  PPID     VSZ    RSS WCHAN            ADDR S NAME")
            print("root             1     0   10000    500 0                  0 S init")
            return 0
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
