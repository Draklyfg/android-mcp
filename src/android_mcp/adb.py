"""A small, defensive wrapper around the Android Debug Bridge (adb).

Every call goes through :meth:`AdbClient._run`, which:

* invokes adb with an argument list (never a shell string),
* enforces a timeout,
* caps captured output, and
* converts failures into :class:`AdbError` with a readable message.

Device selection is explicit: when more than one usable device is attached
the caller must pass a serial, otherwise commands would be ambiguous.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field

DEFAULT_TIMEOUT = 30.0
LONG_TIMEOUT = 180.0
MAX_OUTPUT_BYTES = 4 * 1024 * 1024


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


class AdbClient:
    """Thin client for one adb binary."""

    def __init__(self, adb_path: str | None = None, timeout: float = DEFAULT_TIMEOUT):
        self.adb_path = adb_path or os.environ.get("ADB_PATH") or "adb"
        self.timeout = timeout

    # -- low level ---------------------------------------------------------

    def _run(
        self,
        args: list[str],
        timeout: float | None = None,
        check: bool = True,
    ) -> subprocess.CompletedProcess:
        cmd = [self.adb_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except FileNotFoundError:
            raise AdbError(
                f"adb executable not found: {self.adb_path!r}. "
                "Install Android platform-tools and make sure adb is on PATH, "
                "or set the ADB_PATH environment variable."
            ) from None
        except subprocess.TimeoutExpired:
            raise AdbError(
                f"adb command timed out after {timeout or self.timeout:.0f}s: "
                + " ".join(args)
            ) from None
        if len(proc.stdout) > MAX_OUTPUT_BYTES:
            proc.stdout = proc.stdout[:MAX_OUTPUT_BYTES]
        if check and proc.returncode != 0:
            stderr = proc.stderr.decode("utf-8", "replace").strip()
            raise AdbError(
                f"adb {' '.join(args)} failed (exit {proc.returncode})"
                + (f": {stderr}" if stderr else "")
            )
        return proc

    def _run_text(self, args: list[str], timeout: float | None = None) -> str:
        proc = self._run(args, timeout=timeout)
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

    def exec_out(self, serial: str | None, args: list[str], timeout: float | None = None) -> bytes:
        _, prefix = self._device_args(serial)
        return self._run([*prefix, "exec-out", *args], timeout=timeout).stdout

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
        data = self.exec_out(serial, ["screencap", "-p"], timeout=60.0)
        if not data.startswith(b"\x89PNG"):
            raise AdbError("screencap did not return PNG data")
        return data

    def dump_ui_xml(self, serial: str | None = None) -> str:
        resolved, _ = self._device_args(serial)
        remote = "/sdcard/window_dump.xml"
        self.shell(resolved, ["uiautomator", "dump", remote])
        try:
            return self.exec_out(resolved, ["cat", remote]).decode("utf-8", "replace")
        finally:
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
        self.shell(serial, ["input", "text", escape_input_text(text)])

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
def escape_input_text(text: str) -> str:
    """Escape text for `adb shell input text`.

    Spaces become %s (the input command's encoding); shell metacharacters
    are backslash-escaped because the device shell re-parses the arguments.
    """
    if "\n" in text or "\r" in text:
        raise AdbError("input_text does not accept newlines")
    out: list[str] = []
    for ch in text:
        if ch == "%":
            out.append("%%")
        elif ch == " ":
            out.append("%s")
        elif ch in _SHELL_SPECIALS:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)
