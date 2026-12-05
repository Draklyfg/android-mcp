"""A small, defensive wrapper around the Android Debug Bridge (adb).

Every call goes through :meth:`AdbClient._run`, which:

* invokes adb with an argument list (never a shell string),
* enforces a timeout,
* caps captured output *while it is being read* — both pipes are drained
  by reader threads, and the process is stopped as soon as a stream
  exceeds its byte limit, so a runaway command cannot exhaust memory
  before the cap applies, and
* converts failures into :class:`AdbError` with a readable message.

Device selection is explicit: when more than one usable device is attached
the caller must pass a serial, otherwise commands would be ambiguous.
"""

from __future__ import annotations

import itertools
import os
import re
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass, field

DEFAULT_TIMEOUT = 30.0
LONG_TIMEOUT = 180.0
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
# Screenshots are binary captures that legitimately exceed the text cap;
# they get a larger, still hard, limit of their own.
MAX_SCREENSHOT_BYTES = 32 * 1024 * 1024

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_IEND_CHUNK = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"


class AdbError(RuntimeError):
    """Raised for any adb-level failure (missing binary, timeout, bad exit)."""


@dataclass
class Device:
    serial: str
    state: str
    model: str = ""
    product: str = ""
    device: str = ""
    transport_id: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return self.state == "device"

    def to_dict(self) -> dict:
        return {
            "serial": self.serial,
            "state": self.state,
            "model": self.model,
            "product": self.product,
            "device": self.device,
            "transport_id": self.transport_id,
        }


_DEVICE_KV = re.compile(r"(\S+):(\S*)")


def parse_devices(output: str) -> list[Device]:
    """Parse the output of ``adb devices -l``."""
    devices: list[Device] = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        attrs = dict(_DEVICE_KV.findall(parts[2])) if len(parts) > 2 else {}
        devices.append(
            Device(
                serial=serial,
                state=state,
                model=attrs.pop("model", ""),
                product=attrs.pop("product", ""),
                device=attrs.pop("device", ""),
                transport_id=attrs.pop("transport_id", ""),
                extra=attrs,
            )
        )
    return devices


def _overflowed_streams(proc: subprocess.CompletedProcess) -> str:
    """Name the streams a capped run overflowed: "stdout", "stderr",
    or "stdout and stderr"."""
    streams = []
    if proc.stdout_truncated:
        streams.append("stdout")
    if proc.stderr_truncated:
        streams.append("stderr")
    return " and ".join(streams)


class AdbClient:
    """Thin client for one adb binary."""

    def __init__(self, adb_path: str | None = None, timeout: float = DEFAULT_TIMEOUT):
        self.adb_path = adb_path or os.environ.get("ADB_PATH") or "adb"
        self.timeout = timeout
        self._dump_counter = itertools.count()

    # -- low level ---------------------------------------------------------

    def _run(
        self,
        args: list[str],
        timeout: float | None = None,
        check: bool = True,
        max_output_bytes: int = MAX_OUTPUT_BYTES,
    ) -> subprocess.CompletedProcess:
        """Run adb, streaming both pipes through a hard byte cap.

        The returned process carries ``stdout_truncated`` /
        ``stderr_truncated`` flags: a flag is set when that stream
        produced more than ``max_output_bytes`` and the process was
        stopped early. In that case the exit status is meaningless and
        ``check`` does not raise; the public wrappers (:meth:`_run_text`
        and :meth:`exec_out`) refuse partial output by raising on
        either flag, so only direct callers of this method ever see
        the flags.
        """
        cmd = [self.adb_path, *args]
        effective_timeout = self.timeout if timeout is None else timeout
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
        except FileNotFoundError:
            raise AdbError(
                f"adb executable not found: {self.adb_path!r}. "
                "Install Android platform-tools and make sure adb is on PATH, "
                "or set the ADB_PATH environment variable."
            ) from None

        buffers = {"stdout": bytearray(), "stderr": bytearray()}
        flags = {"stdout_truncated": False, "stderr_truncated": False}
        stopped_for_cap = threading.Event()

        def reader(stream, name: str) -> None:
            buf = buffers[name]
            key = f"{name}_truncated"
            try:
                while True:
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    room = max_output_bytes - len(buf)
                    if room > 0:
                        buf += chunk[:room]
                    if len(chunk) > room and not flags[key]:
                        flags[key] = True
                        stopped_for_cap.set()
                        try:
                            proc.kill()
                        except OSError:
                            pass
                    # Keep draining (discarding) until EOF so the child
                    # can never deadlock on a full pipe.
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        threads = [
            threading.Thread(target=reader, args=(proc.stdout, "stdout"), daemon=True),
            threading.Thread(target=reader, args=(proc.stderr, "stderr"), daemon=True),
        ]
        for thread in threads:
            thread.start()
        try:
            returncode = proc.wait(timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            raise AdbError(
                f"adb command timed out after {effective_timeout:.0f}s: "
                + " ".join(args)
            ) from None
        # The process has exited; the pipes reach EOF immediately after.
        # Give the readers a short grace period to finish draining.
        deadline = time.monotonic() + 5.0
        for thread in threads:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))

        result = subprocess.CompletedProcess(
            cmd, returncode, bytes(buffers["stdout"]), bytes(buffers["stderr"])
        )
        result.stdout_truncated = flags["stdout_truncated"]
        result.stderr_truncated = flags["stderr_truncated"]
        if check and returncode != 0 and not stopped_for_cap.is_set():
            stderr = result.stderr.decode("utf-8", "replace").strip()
            raise AdbError(
                f"adb {' '.join(args)} failed (exit {returncode})"
                + (f": {stderr}" if stderr else "")
            )
        return result

    def _run_text(self, args: list[str], timeout: float | None = None) -> str:
        proc = self._run(args, timeout=timeout)
        if proc.stdout_truncated or proc.stderr_truncated:
            raise AdbError(
                f"adb {' '.join(args)} produced more than "
                f"{MAX_OUTPUT_BYTES} bytes on "
                f"{_overflowed_streams(proc)} and was stopped; "
                "refusing to use the partial output"
            )
        return proc.stdout.decode("utf-8", "replace")

    # -- device discovery --------------------------------------------------

    def devices(self) -> list[Device]:
        return parse_devices(self._run_text(["devices", "-l"]))

    def resolve_serial(self, serial: str | None = None) -> str:
        """Return the serial to talk to, or raise AdbError if ambiguous."""
        if serial:
            return serial
        usable = [d for d in self.devices() if d.usable]
        if not usable:
            raise AdbError(
                "no Android device connected and authorised. "
                "Check `adb devices` and accept the USB debugging prompt."
            )
        if len(usable) > 1:
            serials = ", ".join(d.serial for d in usable)
            raise AdbError(
                f"multiple devices connected ({serials}); pass a serial explicitly."
            )
        return usable[0].serial

    # -- per-device helpers --------------------------------------------------

    def _device_args(self, serial: str | None) -> tuple[str, list[str]]:
        resolved = self.resolve_serial(serial)
        return resolved, ["-s", resolved]

    def shell(self, serial: str | None, args: list[str], timeout: float | None = None) -> str:
        _, prefix = self._device_args(serial)
        return self._run_text([*prefix, "shell", *args], timeout=timeout)

    def exec_out(
        self,
        serial: str | None,
        args: list[str],
        timeout: float | None = None,
        max_output_bytes: int | None = None,
    ) -> bytes:
        """Run ``adb exec-out`` and return its stdout as bytes.

        Binary data is useless when partial, so an over-cap capture
        raises instead of returning truncated bytes. The check covers
        *both* streams: a flood on stderr overflowed the same shared
        cap and stopped the process just as surely, so it must not
        hand back a partial capture either.
        """
        _, prefix = self._device_args(serial)
        limit = MAX_OUTPUT_BYTES if max_output_bytes is None else max_output_bytes
        proc = self._run(
            [*prefix, "exec-out", *args], timeout=timeout, max_output_bytes=limit
        )
        if proc.stdout_truncated or proc.stderr_truncated:
            raise AdbError(
                f"adb exec-out {' '.join(args)} produced more than {limit} "
                f"bytes on {_overflowed_streams(proc)} and was stopped; "
                "refusing to use the partial output"
            )
        return proc.stdout

    def getprop(self, serial: str | None, name: str | None = None) -> str:
        args = ["getprop"] + ([name] if name else [])
        return self.shell(serial, args).strip()

    def device_info(self, serial: str | None = None) -> dict:
        resolved, _ = self._device_args(serial)
        raw = self.getprop(resolved)
        props: dict[str, str] = {}
        for line in raw.splitlines():
            m = re.match(r"\[(.+?)\]: \[(.*)\]\s*$", line.strip())
            if m:
                props[m.group(1)] = m.group(2)
        battery = ""
        try:
            out = self.shell(resolved, ["dumpsys", "battery"])
            m = re.search(r"level:\s*(\d+)", out)
            if m:
                battery = m.group(1)
        except AdbError:
            pass
        return {
            "serial": resolved,
            "model": props.get("ro.product.model", ""),
            "manufacturer": props.get("ro.product.manufacturer", ""),
            "brand": props.get("ro.product.brand", ""),
            "device": props.get("ro.product.device", ""),
            "android_version": props.get("ro.build.version.release", ""),
            "sdk": props.get("ro.build.version.sdk", ""),
            "build_id": props.get("ro.build.id", ""),
            "battery_level": battery,
        }

    # -- screen / UI ---------------------------------------------------------

    def screenshot_png(self, serial: str | None = None) -> bytes:
        data = self.exec_out(
            serial,
            ["screencap", "-p"],
            timeout=60.0,
            max_output_bytes=MAX_SCREENSHOT_BYTES,
        )
        if not data.startswith(_PNG_SIGNATURE):
            raise AdbError("screencap did not return PNG data")
        if not data.endswith(_PNG_IEND_CHUNK):
            raise AdbError(
                "screencap returned an incomplete PNG (the final IEND chunk "
                "is missing); the capture was truncated"
            )
        return data

    def dump_ui_xml(self, serial: str | None = None) -> str:
        resolved, _ = self._device_args(serial)
        # A unique remote file per call: concurrent dumps must never
        # overwrite or delete each other's output.
        unique = (
            f"{os.getpid()}-{next(self._dump_counter)}-{secrets.token_hex(6)}"
        )
        remote = f"/sdcard/window_dump_{unique}.xml"
        try:
            self.shell(resolved, ["uiautomator", "dump", remote])
            return self.exec_out(resolved, ["cat", remote]).decode("utf-8", "replace")
        finally:
            # Clean up only this call's own file. A cleanup failure must
            # never mask the dump result (or its error), so it is ignored.
            try:
                self.shell(resolved, ["rm", "-f", remote])
            except AdbError:
                pass

    # -- input ---------------------------------------------------------------

    def tap(self, serial: str | None, x: int, y: int) -> None:
        self.shell(serial, ["input", "tap", str(int(x)), str(int(y))])

    def swipe(self, serial: str | None, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.shell(
            serial,
            [
                "input", "swipe",
                str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)),
                str(max(0, int(duration_ms))),
            ],
        )

    def press_key(self, serial: str | None, keycode: int) -> None:
        self.shell(serial, ["input", "keyevent", str(int(keycode))])

    def input_text(self, serial: str | None, text: str) -> None:
        for arg in input_text_arguments(text):
            self.shell(serial, ["input", "text", arg])

    # -- apps ------------------------------------------------------------------

    def launch_app(self, serial: str | None, package: str) -> str:
        validate_package_name(package)
        return self.shell(
            serial,
            ["monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"],
        )

    def list_packages(self, serial: str | None = None, third_party_only: bool = False) -> list[str]:
        args = ["pm", "list", "packages"]
        if third_party_only:
            args.append("-3")
        out = self.shell(serial, args)
        return sorted(
            line[len("package:"):].strip()
            for line in out.splitlines()
            if line.startswith("package:")
        )

    def install_apk(self, serial: str | None, path: str) -> str:
        if not os.path.isfile(path):
            raise AdbError(f"APK file not found: {path}")
        _, prefix = self._device_args(serial)
        return self._run_text(
            [*prefix, "install", "-r", path], timeout=LONG_TIMEOUT
        ).strip()

    def uninstall_package(self, serial: str | None, package: str) -> str:
        validate_package_name(package)
        _, prefix = self._device_args(serial)
        return self._run_text([*prefix, "uninstall", package]).strip()

    # -- logs ------------------------------------------------------------------

    def logcat(self, serial: str | None, lines: int = 200, filter_text: str | None = None) -> str:
        lines = max(1, min(int(lines), 1000))
        _, prefix = self._device_args(serial)
        out = self._run_text(
            [*prefix, "logcat", "-d", "-t", str(lines)], timeout=60.0
        )
        entries = out.splitlines()
        if filter_text:
            entries = [e for e in entries if filter_text in e]
        return "\n".join(entries)


_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")


def validate_package_name(package: str) -> None:
    if not _PACKAGE_RE.match(package or ""):
        raise AdbError(f"invalid package name: {package!r}")


_SHELL_SPECIALS = '\\"$`!&;|<>()\''


def _validate_input_text(text: str) -> None:
    for ch in text:
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise AdbError(
                "input_text cannot type control characters "
                f"(newline, tab, U+{ord(ch):04X}, ...): the Android "
                "`input text` command has no encoding for them"
            )


def _encode_input_segment(text: str) -> str:
    """Encode one segment for a single `input text` invocation.

    The encoding follows the AOSP ``Input.java`` ``sendText`` algorithm
    exactly: it rewrites *only* the two-character sequence ``%s`` into a
    space. A ``%`` followed by anything else (including another ``%`` or
    the end of the string) is passed through unchanged — ``%%`` is NOT
    an escape, so percent signs are never doubled here. Spaces therefore
    become ``%s`` and every other character is sent literally, with
    device-shell metacharacters backslash-escaped because the device
    shell re-parses the argument before ``input`` sees it.
    """
    out: list[str] = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in _SHELL_SPECIALS:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def escape_input_text(text: str) -> str:
    """Escape text for a single `adb shell input text` call.

    Kept for callers that build one invocation themselves. Note the one
    case a single call cannot express: a literal ``%s`` in the text,
    which AOSP always decodes as a space. :func:`input_text_arguments`
    (used by :meth:`AdbClient.input_text`) handles that case by
    splitting the text into several calls.
    """
    _validate_input_text(text)
    return _encode_input_segment(text)


def input_text_arguments(text: str) -> list[str]:
    """Plan the `input text` arguments needed to type ``text`` literally.

    Usually this is a single argument. The exception is a literal ``%``
    immediately followed by a literal ``s``: inside one invocation AOSP
    would decode that pair as a space, so the current call is ended
    right after the ``%`` and the ``s`` starts a fresh call, where it is
    typed as an ordinary letter. Concatenating what each call types
    reproduces ``text`` exactly.
    """
    _validate_input_text(text)
    segments: list[str] = []
    current: list[str] = []
    previous = ""
    for ch in text:
        if ch == "s" and previous == "%":
            segments.append("".join(current))
            current = []
        current.append(ch)
        previous = ch
    segments.append("".join(current))
    return [_encode_input_segment(segment) for segment in segments]
