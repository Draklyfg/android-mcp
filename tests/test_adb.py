import pytest

from android_mcp.adb import AdbClient, AdbError, escape_input_text, parse_devices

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
    assert escape_input_text("100%") == "100%%"
    assert escape_input_text("a&b") == "a\\&b"
    assert escape_input_text('say "hi"') == 'say%s\\"hi\\"'
    with pytest.raises(AdbError):
        escape_input_text("line1\nline2")
