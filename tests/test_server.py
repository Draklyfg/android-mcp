"""Unit tests for the tool functions in android_mcp.server.

The client is replaced with a recording stub; the end-to-end behaviour
over stdio is covered by test_server_e2e.py.
"""

import pytest

from android_mcp import server


class StubClient:
    def __init__(self):
        self.calls = []

    def press_key(self, serial, code):
        self.calls.append(("press_key", serial, code))

    def swipe(self, serial, x1, y1, x2, y2, duration_ms):
        self.calls.append(("swipe", serial, x1, y1, x2, y2, duration_ms))

    def input_text(self, serial, text):
        self.calls.append(("input_text", serial, text))


@pytest.fixture()
def stub(monkeypatch):
    client = StubClient()
    monkeypatch.setattr(server, "get_client", lambda: client)
    return client


def test_press_key_by_name_and_number(stub):
    assert server.press_key("HOME") == "pressed HOME (3)"
    assert server.press_key("66") == "pressed 66 (66)"
    assert server.press_key("  enter ") == "pressed ENTER (66)"
    assert [call[2] for call in stub.calls] == [3, 66, 66]


@pytest.mark.parametrize(
    "key",
    [
        "²",  # isdigit() is True but int() rejects it
        "６６",  # full-width digits are not ASCII digits
        "9" * 5000,  # would hit int()'s conversion limit
        "-1",
        "NOPE",
        "",
    ],
)
def test_press_key_invalid_keys_are_readable_errors(stub, key):
    with pytest.raises(RuntimeError, match="unknown key") as excinfo:
        server.press_key(key)
    # The offending input is not echoed back unbounded.
    assert len(str(excinfo.value)) < 250
    assert stub.calls == []


def test_press_key_out_of_range(stub):
    with pytest.raises(RuntimeError, match="out of range"):
        server.press_key("10001")
    with pytest.raises(RuntimeError, match="out of range"):
        server.press_key("99999")
    assert stub.calls == []


def test_swipe_negative_duration_receipt_matches_clamp(stub):
    # The client clamps a negative duration to 0; the receipt must
    # report what was actually sent, not the requested -500.
    assert server.swipe(0, 0, 100, 100, duration_ms=-500) == (
        "swiped (0, 0) -> (100, 100) in 0ms"
    )
    assert stub.calls == [("swipe", None, 0, 0, 100, 100, 0)]
    assert server.swipe(0, 0, 100, 100, duration_ms=250).endswith("in 250ms")


def test_input_text_empty_is_noop_receipt(stub):
    assert server.input_text("") == "typed 0 characters"
