import io
import os
import re
import subprocess
import threading
import time

import pytest

from android_mcp.adb import (
    MAX_OUTPUT_BYTES,
    AdbClient,
    AdbError,
    _describe_args,
    _kill_process_tree,
    _overflowed_streams,
    _stderr_snippet,
    escape_input_text,
    input_text_arguments,
    parse_devices,
    validate_package_name,
)

SAMPLE = """List of devices attached
emulator-5554\tdevice product:sdk_gphone model:Pixel_8 device:emu64a transport_id:1
R5CR30ABCDE\tunauthorized transport_id:2

"""


def test_parse_devices():
    devices = parse_devices(SAMPLE)
    assert len(devices) == 2
    d = devices[0]
    assert d.serial == "emulator-5554"
    assert d.state == "device"
    assert d.usable
    assert d.model == "Pixel_8"
    assert d.device == "emu64a"
    assert d.transport_id == "1"
    assert not devices[1].usable


def test_parse_devices_empty():
    assert parse_devices("List of devices attached\n\n") == []


def test_devices_via_fake(client):
    devices = client.devices()
    assert [d.serial for d in devices] == ["emulator-5554", "R5CR30ABCDE"]
    assert client.resolve_serial() == "emulator-5554"
    assert client.resolve_serial("anything") == "anything"


def test_device_info(client):
    info = client.device_info()
    assert info["model"] == "Pixel 8"
    assert info["manufacturer"] == "Google"
    assert info["android_version"] == "14"
    assert info["sdk"] == "34"
    assert info["battery_level"] == "87"
    assert info["serial"] == "emulator-5554"


def test_no_device(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "empty")
    c = AdbClient(adb_path=fake_adb)
    assert c.devices() == []
    with pytest.raises(AdbError, match="no Android device"):
        c.resolve_serial()


def test_multiple_devices_ambiguous(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "multi")
    c = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="multiple devices"):
        c.resolve_serial()
    # explicit serial still works
    assert c.resolve_serial("R5CR30ABCDE") == "R5CR30ABCDE"


def test_missing_adb_binary():
    c = AdbClient(adb_path="/nonexistent/path/adb")
    with pytest.raises(AdbError, match="not found"):
        c.devices()


def test_timeout(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "sleep")
    c = AdbClient(adb_path=fake_adb, timeout=0.5)
    with pytest.raises(AdbError, match="timed out"):
        c.devices()


def test_adb_failure(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "fail")
    c = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="device not found"):
        c.shell(None, ["getprop"])


def test_screenshot_png(client):
    data = client.screenshot_png()
    assert data.startswith(b"\x89PNG")


def test_logcat_bounded(client):
    out = client.logcat(None, lines=5)
    assert len(out.splitlines()) == 5
    out = client.logcat(None, lines=99999)
    assert len(out.splitlines()) == 1000  # clamped


def test_logcat_filter(client):
    out = client.logcat(None, lines=50, filter_text="log line 7")
    lines = out.splitlines()
    assert lines and all("log line 7" in line for line in lines)


def test_list_packages(client):
    pkgs = client.list_packages()
    assert pkgs == sorted(pkgs)
    assert "com.example.app" in pkgs
    assert client.list_packages(third_party_only=True) == ["com.example.app"]


def test_install_missing_file(client, tmp_path):
    with pytest.raises(AdbError, match="not found"):
        client.install_apk(None, str(tmp_path / "nope.apk"))


def test_install_and_uninstall(client, tmp_path):
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"fake")
    assert client.install_apk(None, str(apk)) == "Success"
    assert client.uninstall_package(None, "com.example.app") == "Success"


def test_invalid_package_name(client):
    with pytest.raises(AdbError, match="invalid package"):
        client.uninstall_package(None, "not a package!")


def test_escape_input_text():
    assert escape_input_text("hello world") == "hello%sworld"
    # AOSP does NOT treat %% as an escape: percents are never doubled.
    assert escape_input_text("100%") == "100%"
    assert escape_input_text("%%") == "%%"
    assert escape_input_text("https://example.com/a%20b") == "https://example.com/a%20b"
    assert escape_input_text("a&b") == "a\\&b"
    assert escape_input_text('say "hi"') == 'say%s\\"hi\\"'
    with pytest.raises(AdbError):
        escape_input_text("line1\nline2")
    with pytest.raises(AdbError):
        escape_input_text("tab\there")


def _aosp_send_text_decode(argument: str) -> str:
    """Faithful port of AOSP Input.java `sendText` percent handling.

    The device shell strips backslash escapes before `input` runs, so
    undo those first; then apply the exact AOSP loop: only the pair
    `%s` is rewritten (to a space); every other `%` survives as-is.
    """
    argument = re.sub(r"\\(.)", r"\1", argument)
    buff = list(argument)
    escape = False
    i = 0
    while i < len(buff):
        if escape:
            escape = False
            if buff[i] == "s":
                buff[i] = " "
                del buff[i - 1]
                i -= 1
        if i < len(buff) and buff[i] == "%":
            escape = True
        i += 1
    return "".join(buff)


@pytest.mark.parametrize(
    "text",
    [
        "100%",
        "50%sale",
        "hello world",
        "https://example.com/a%20b",
        "%%",
        "%%%",
        "%%%%",
        "%s",
        "%%s",
        "%s%s",
        "100% sure",
        "50% off today",
        "a b%c",
        "%",
        "s",
        "%S",
        "trailing %",
        "% leading",
        "a&b",
        'say "hi"',
        "back\\slash",
        "100%% guaranteed",
        " ",
        "  spaced  ",
        "mix %s and %s%",
        "plain",
    ],
)
def test_input_text_arguments_type_literally(text):
    planned = input_text_arguments(text)
    typed = "".join(_aosp_send_text_decode(arg) for arg in planned)
    assert typed == text


def test_input_text_arguments_plans():
    assert input_text_arguments("hello world") == ["hello%sworld"]
    assert input_text_arguments("100%") == ["100%"]
    assert input_text_arguments("https://example.com/a%20b") == [
        "https://example.com/a%20b"
    ]
    # A literal %s cannot live in one call: split between % and s.
    assert input_text_arguments("%s") == ["%", "s"]
    assert input_text_arguments("50%sale") == ["50%", "sale"]
    assert input_text_arguments("%%s") == ["%%", "s"]


def test_input_text_splits_calls_for_literal_percent_s():
    client = AdbClient(adb_path="adb")
    calls: list[list[str]] = []
    client.shell = lambda serial, args, timeout=None: calls.append(args) or ""
    client.input_text(None, "50%sale")
    assert calls == [["input", "text", "50%"], ["input", "text", "sale"]]
    calls.clear()
    client.input_text(None, "hello world")
    assert calls == [["input", "text", "hello%sworld"]]


def test_dump_ui_xml_concurrent_calls_use_separate_files(
    monkeypatch, fake_adb, tmp_path
):
    state = tmp_path / "device-fs"
    state.mkdir()
    monkeypatch.setenv("FAKE_ADB_STATE", str(state))
    client = AdbClient(adb_path=fake_adb)
    results: dict[int, str] = {}
    errors: dict[int, Exception] = {}

    def call(idx: int) -> None:
        try:
            results[idx] = client.dump_ui_xml()
        except Exception as exc:  # pragma: no cover - failure path
            errors[idx] = exc

    threads = [threading.Thread(target=call, args=(i,)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert not errors
    # Each call read back its own dump (the fake embeds the remote path).
    assert results[0] != results[1]
    assert "window_dump_" in results[0]
    assert "window_dump_" in results[1]
    # ... and each removed only its own file, leaving nothing behind.
    assert list(state.iterdir()) == []


def test_dump_ui_xml_cleanup_failure_does_not_mask_success(
    monkeypatch, fake_adb, tmp_path
):
    state = tmp_path / "device-fs"
    state.mkdir()
    monkeypatch.setenv("FAKE_ADB_STATE", str(state))
    monkeypatch.setenv("FAKE_ADB_RM_FAIL", "1")
    client = AdbClient(adb_path=fake_adb)
    xml = client.dump_ui_xml()
    assert xml.startswith("<?xml")


def test_dump_ui_xml_pull_failure_reports_and_cleans_up(
    monkeypatch, fake_adb, tmp_path
):
    state = tmp_path / "device-fs"
    state.mkdir()
    monkeypatch.setenv("FAKE_ADB_STATE", str(state))
    monkeypatch.setenv("FAKE_ADB_CAT_FAIL", "1")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="No such file"):
        client.dump_ui_xml()
    assert list(state.iterdir()) == []


def test_run_caps_stdout_while_streaming(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "spam")
    client = AdbClient(adb_path=fake_adb)
    proc = client._run(["shell", "getprop"])
    assert len(proc.stdout) == MAX_OUTPUT_BYTES
    assert proc.stdout_truncated
    assert not proc.stderr_truncated


def test_run_flooded_stderr_is_capped_without_deadlock(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "spamerr")
    client = AdbClient(adb_path=fake_adb)
    # Completing at all proves the two pipes are drained concurrently.
    proc = client._run(["shell", "getprop"])
    assert len(proc.stderr) == MAX_OUTPUT_BYTES
    assert proc.stderr_truncated
    assert proc.stdout == b"some stdout\n"


def test_screenshot_truncated_png_rejected(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "truncpng")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="incomplete PNG"):
        client.screenshot_png()


def test_screenshot_missing_iend_rejected(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "noiend")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="incomplete PNG"):
        client.screenshot_png()


def test_screenshot_oversized_capture_rejected(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "bigpng")
    monkeypatch.setattr("android_mcp.adb.MAX_SCREENSHOT_BYTES", 1024)
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="more than 1024 bytes"):
        client.screenshot_png()


def test_shell_stdout_over_cap_raises_instead_of_partial_text(
    monkeypatch, fake_adb
):
    monkeypatch.setenv("FAKE_ADB_MODE", "spam")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="more than .* bytes on stdout"):
        client.shell(None, ["getprop"])


def test_shell_stderr_over_cap_raises_instead_of_partial_text(
    monkeypatch, fake_adb
):
    monkeypatch.setenv("FAKE_ADB_MODE", "spamerr")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="more than .* bytes on stderr"):
        client.shell(None, ["getprop"])


def test_shell_both_streams_over_cap_raises(monkeypatch, fake_adb):
    # Both streams flood at once. Whichever trips the cap first stops
    # the process, so the error may name one stream or both — but it
    # must raise, and draining both pipes must not deadlock.
    monkeypatch.setenv("FAKE_ADB_MODE", "spamboth")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="more than .* bytes on (stdout|stderr)"):
        client.shell(None, ["getprop"])


def test_overflowed_streams_names_both_when_both_flags_set():
    class FakeProc:
        stdout_truncated = True
        stderr_truncated = True

    assert _overflowed_streams(FakeProc()) == "stdout and stderr"
    FakeProc.stderr_truncated = False
    assert _overflowed_streams(FakeProc()) == "stdout"
    FakeProc.stdout_truncated = False
    FakeProc.stderr_truncated = True
    assert _overflowed_streams(FakeProc()) == "stderr"


def test_exec_out_stderr_over_cap_raises_instead_of_partial_binary(
    monkeypatch, fake_adb
):
    # The fake returns a small valid screencap on stdout but floods
    # stderr past the shared cap; the capture must not come back.
    monkeypatch.setenv("FAKE_ADB_MODE", "spamerr")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="more than .* bytes on stderr"):
        client.exec_out(None, ["screencap", "-p"])


def test_normal_output_and_screenshot_unchanged_by_truncation_checks(client):
    assert client.getprop(None, "ro.product.model") == "Pixel 8"
    data = client.screenshot_png()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")


def _fake_adb_processes(fake_adb: str) -> list[int]:
    """Pids whose command line mentions the fake adb script."""
    pids = []
    proc_root = "/proc"
    if not os.path.isdir(proc_root):
        return pids
    for name in os.listdir(proc_root):
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(proc_root, name, "cmdline"), "rb") as fh:
                cmdline = fh.read().decode("utf-8", "replace")
        except OSError:
            continue
        if fake_adb in cmdline:
            pids.append(int(name))
    return pids


def test_over_cap_kill_leaves_no_child_process(monkeypatch, fake_adb):
    if not os.path.isdir("/proc"):
        pytest.skip("needs /proc to look for leftover processes")
    monkeypatch.setenv("FAKE_ADB_MODE", "spam")
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="on stdout"):
        client.shell(None, ["getprop"])
    assert _fake_adb_processes(fake_adb) == []


# -- regression tests: process handling, validation, error messages ------


def test_run_does_not_inherit_stdin_and_starts_new_session(monkeypatch):
    captured = {}

    class FakeProc:
        pid = 424242
        stdout = io.BytesIO(b"out")
        stderr = io.BytesIO(b"")

        def wait(self, timeout=None):
            return 0

        def kill(self):  # pragma: no cover - should not be needed
            pass

    def fake_popen(cmd, **kwargs):
        captured.update(kwargs)
        return FakeProc()

    monkeypatch.setattr("android_mcp.adb.subprocess.Popen", fake_popen)
    client = AdbClient(adb_path="adb")
    proc = client._run(["devices"])
    assert proc.stdout == b"out"
    # stdin must not be the server's MCP transport, and the child gets
    # its own session so the whole tree can be killed on timeout/cap.
    assert captured["stdin"] is subprocess.DEVNULL
    assert captured["start_new_session"] is True


@pytest.mark.parametrize("ch", list("*?[]#~{}"))
def test_escape_input_text_glob_comment_tilde_brace(ch):
    # The device shell would expand or comment these out; they must be
    # backslash-escaped so the text is typed literally.
    assert escape_input_text(f"a{ch}b") == f"a\\{ch}b"


def test_input_text_glob_and_friends_type_literally():
    text = "*.txt ? [abc] #tag ~/x {a,b} $HOME `id`"
    planned = input_text_arguments(text)
    typed = "".join(_aosp_send_text_decode(arg) for arg in planned)
    assert typed == text


def test_input_text_empty_is_noop():
    assert input_text_arguments("") == []
    assert escape_input_text("") == ""
    client = AdbClient(adb_path="adb")
    calls: list[list[str]] = []
    client.shell = lambda serial, args, timeout=None: calls.append(args) or ""
    client.input_text(None, "")
    assert calls == []  # no empty argument is ever sent to the device


@pytest.mark.parametrize("text", ["\ud800", "ok\udcffno"])
def test_input_text_lone_surrogate_rejected(text):
    with pytest.raises(AdbError, match="surrogate"):
        input_text_arguments(text)
    with pytest.raises(AdbError, match="surrogate"):
        escape_input_text(text)


def test_overflow_detected_without_waiting_for_more_output(
    monkeypatch, fake_adb
):
    # The fake writes past the cap, flushes, then hangs with stdout
    # still open. A buffered read would wait for 64 KiB or EOF and
    # only the timeout would fire; the cap must trip on the bytes
    # already received and stop the process promptly.
    monkeypatch.setenv("FAKE_ADB_MODE", "overflowhang")
    client = AdbClient(adb_path=fake_adb, timeout=30)
    started = time.monotonic()
    proc = client._run(["shell", "getprop"], max_output_bytes=1024)
    assert time.monotonic() - started < 10
    assert proc.stdout_truncated
    assert len(proc.stdout) == 1024


def _wait_until_pid_dead(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.05)
    return False


def test_grandchild_holding_pipes_is_error_not_partial(monkeypatch, fake_adb, tmp_path):
    # adb exits but a descendant keeps stdout/stderr open: after the
    # grace period this must raise instead of returning partial data,
    # and the descendant must be killed with the process group.
    monkeypatch.setenv("FAKE_ADB_MODE", "grandchild")
    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("FAKE_ADB_CHILD_PID", str(pid_file))
    monkeypatch.setattr("android_mcp.adb._READER_GRACE_SECONDS", 0.5)
    client = AdbClient(adb_path=fake_adb)
    started = time.monotonic()
    with pytest.raises(AdbError, match="pipes stayed open"):
        client.shell(None, ["getprop"])
    assert time.monotonic() - started < 10
    child_pid = int(pid_file.read_text())
    assert _wait_until_pid_dead(child_pid)


def test_timeout_kills_whole_process_group(monkeypatch, fake_adb, tmp_path):
    monkeypatch.setenv("FAKE_ADB_MODE", "sleepgrandchild")
    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("FAKE_ADB_CHILD_PID", str(pid_file))
    client = AdbClient(adb_path=fake_adb, timeout=30)
    with pytest.raises(AdbError, match="timed out"):
        client._run(["shell", "getprop"], timeout=0.5)
    child_pid = int(pid_file.read_text())
    assert _wait_until_pid_dead(child_pid)


def test_kill_process_tree_falls_back_without_killpg(monkeypatch):
    # Windows has no os.killpg: killing must fall back to proc.kill()
    # instead of crashing.
    if hasattr(os, "killpg"):
        monkeypatch.delattr(os, "killpg")

    class FakeProc:
        pid = 424242
        killed = False

        def kill(self):
            self.killed = True

    proc = FakeProc()
    _kill_process_tree(proc)
    assert proc.killed


def test_kill_process_tree_falls_back_when_group_gone(monkeypatch):
    def raising_killpg(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", raising_killpg, raising=False)

    class FakeProc:
        pid = 424242
        killed = False

        def kill(self):
            self.killed = True

    proc = FakeProc()
    _kill_process_tree(proc)
    assert proc.killed


@pytest.mark.parametrize(
    "exc",
    [
        PermissionError(13, "Permission denied"),
        OSError(7, "Argument list too long"),
        OSError(24, "Too many open files"),
    ],
)
def test_popen_oserror_becomes_adb_error(monkeypatch, exc):
    def raising_popen(cmd, **kwargs):
        raise exc

    monkeypatch.setattr("android_mcp.adb.subprocess.Popen", raising_popen)
    client = AdbClient(adb_path="/some/adb")
    with pytest.raises(AdbError, match="could not start adb"):
        client.devices()


def test_unencodable_argument_becomes_adb_error(fake_adb):
    client = AdbClient(adb_path=fake_adb)
    with pytest.raises(AdbError, match="could not start adb"):
        client._run(["shell", "echo", "\ud800"])


def test_press_key_client_range_validation():
    client = AdbClient(adb_path="adb")
    calls: list[list[str]] = []
    client.shell = lambda serial, args, timeout=None: calls.append(args) or ""
    client.press_key(None, 66)
    assert calls == [["input", "keyevent", "66"]]
    for bad in (-1, 10001, 10**5000):
        with pytest.raises(AdbError, match="out of range"):
            client.press_key(None, bad)
    assert len(calls) == 1  # nothing invalid reached the device


def test_package_name_trailing_newline_rejected():
    validate_package_name("com.example.app")
    with pytest.raises(AdbError, match="invalid package"):
        validate_package_name("com.example.app\n")


def test_parse_devices_daemon_lines_and_no_permissions():
    output = (
        "* daemon not running; starting now at tcp:5037\n"
        "* daemon started successfully\n"
        "List of devices attached\n"
        "????????????\tno permissions (user in plugdev group; are your "
        "udev rules wrong?); see "
        "[http://developer.android.com/tools/device.html]\n"
        "R5CR30ABCDE\tno permissions transport_id:2\n"
        "emulator-5554\tdevice product:sdk_gphone model:Pixel_8 "
        "device:emu64a transport_id:1\n"
    )
    devices = parse_devices(output)
    assert [d.serial for d in devices] == [
        "????????????",
        "R5CR30ABCDE",
        "emulator-5554",
    ]
    assert devices[0].state == "no permissions"
    assert not devices[0].usable
    assert devices[0].extra == {}  # the explanation is not attributes
    assert devices[1].state == "no permissions"
    assert devices[1].transport_id == "2"
    assert devices[2].state == "device"
    assert devices[2].model == "Pixel_8"


def test_describe_args_redacts_typed_text_and_bounds_length():
    secret = "s3cr3t-" + "x" * 500
    described = _describe_args(
        ["-s", "emulator-5554", "shell", "input", "text", secret]
    )
    assert secret not in described
    assert "characters of typed text" in described
    long_arg = _describe_args(["shell", "echo", "y" * 5000])
    assert len(long_arg) < 260
    assert "characters omitted" in long_arg


def test_stderr_snippet_is_bounded():
    snippet = _stderr_snippet(b"a" * 1000 + b"MIDDLE" + b"b" * 1000)
    assert len(snippet) < 600
    assert "stderr truncated" in snippet
    assert snippet.startswith("a")
    assert snippet.endswith("b")
    assert "MIDDLE" not in snippet
    assert _stderr_snippet(b"short error\n") == "short error"


def test_input_text_failure_does_not_echo_text(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "fail")
    client = AdbClient(adb_path=fake_adb)
    secret = "my-password-" + "z" * 300
    with pytest.raises(AdbError) as excinfo:
        client.input_text(None, secret)
    assert secret not in str(excinfo.value)
    assert "characters of typed text" in str(excinfo.value)


def test_input_text_timeout_does_not_echo_text(monkeypatch, fake_adb):
    monkeypatch.setenv("FAKE_ADB_MODE", "sleep")
    client = AdbClient(adb_path=fake_adb)
    secret = "my-password-" + "z" * 300
    with pytest.raises(AdbError, match="timed out") as excinfo:
        client._run(["shell", "input", "text", secret], timeout=0.3)
    assert secret not in str(excinfo.value)
