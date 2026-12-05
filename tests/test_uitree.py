import pytest

from android_mcp.uitree import parse_bounds, parse_ui_tree

XML = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" text="" content-desc="" resource-id="" bounds="[0,0][1080,2400]" clickable="false" enabled="true">
    <node class="android.widget.TextView" text="Hello" content-desc="" resource-id="com.example.app:id/title" bounds="[40,100][1040,220]" clickable="false" enabled="true" />
    <node class="android.widget.Button" text="OK" content-desc="Confirm" resource-id="com.example.app:id/ok" bounds="[40,300][1040,420]" clickable="true" enabled="true" />
    <node class="android.widget.ImageView" text="" content-desc="" resource-id="" bounds="[0,500][100,600]" clickable="false" enabled="false" />
  </node>
</hierarchy>
"""


def test_tree_structure():
    out = parse_ui_tree(XML)
    lines = out.splitlines()
    assert len(lines) == 4
    assert lines[0].startswith("FrameLayout")
    assert lines[1].startswith("  TextView")
    assert 'text="Hello"' in lines[1]
    assert "id=title" in lines[1]
    assert "bounds=[40,100][1040,220]" in lines[1]


def test_clickable_and_desc():
    out = parse_ui_tree(XML)
    button = [line for line in out.splitlines() if "Button" in line][0]
    assert "[clickable]" in button
    assert 'desc="Confirm"' in button


def test_disabled_flag():
    out = parse_ui_tree(XML)
    image = [line for line in out.splitlines() if "ImageView" in line][0]
    assert "[disabled]" in image


def test_malformed_xml():
    with pytest.raises(ValueError):
        parse_ui_tree("<hierarchy><node>")


def test_unexpected_root():
    with pytest.raises(ValueError):
        parse_ui_tree("<somethingelse />")


def test_truncation():
    children = "".join(
        '<node class="android.widget.TextView" text="x" bounds="[0,0][1,1]" />'
        for _ in range(50)
    )
    xml = f'<hierarchy><node class="android.widget.FrameLayout">{children}</node></hierarchy>'
    out = parse_ui_tree(xml, max_nodes=10)
    assert "truncated at 10 nodes" in out


def test_parse_bounds():
    assert parse_bounds("[40,100][1040,220]") == (40, 100, 1040, 220)
    assert parse_bounds("nonsense") is None
    assert parse_bounds("") is None
