"""Render uiautomator XML dumps as a compact, readable text tree.

The raw XML is verbose (every node repeats a dozen empty attributes). This
module keeps only what matters for understanding and interacting with the
screen: class, text, content description, resource id, bounds, and the
interactive flags.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

MAX_NODES = 500

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def _short_class(name: str) -> str:
    return name.rsplit(".", 1)[-1] if name else "?"


def _short_id(rid: str) -> str:
    # android:id/content -> content, com.example:id/title -> title
    if "/" in rid:
        return rid.rsplit("/", 1)[-1]
    return rid


def _node_label(node: ET.Element) -> str:
    parts: list[str] = [_short_class(node.get("class", ""))]
    text = node.get("text", "")
    desc = node.get("content-desc", "")
    rid = node.get("resource-id", "")
    if text:
        parts.append(f'text="{text}"')
    if desc:
        parts.append(f'desc="{desc}"')
    if rid:
        parts.append(f"id={_short_id(rid)}")
    bounds = node.get("bounds", "")
    if bounds:
        parts.append(f"bounds={bounds}")
    flags = []
    for attr in ("clickable", "scrollable", "long-clickable", "checkable", "focused", "selected"):
        if node.get(attr) == "true":
            flags.append(attr)
    if node.get("enabled") == "false":
        flags.append("disabled")
    if flags:
        parts.append("[" + ",".join(flags) + "]")
    return " ".join(parts)


def parse_ui_tree(xml_text: str, max_nodes: int = MAX_NODES) -> str:
    """Convert a uiautomator dump into indented plain text.

    Raises ValueError on malformed XML.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"could not parse UI dump XML: {exc}") from None

    lines: list[str] = []
    count = 0
    truncated = False

    def walk(node: ET.Element, depth: int) -> None:
        nonlocal count, truncated
        if count >= max_nodes:
            truncated = True
            return
        count += 1
        lines.append("  " * depth + _node_label(node))
        for child in node:
            if child.tag == "node":
                walk(child, depth + 1)

    # The dump root is <hierarchy>; its <node> children are the top level.
    if root.tag == "hierarchy":
        for child in root:
            if child.tag == "node":
                walk(child, 0)
    elif root.tag == "node":
        walk(root, 0)
    else:
        raise ValueError(f"unexpected UI dump root element: {root.tag!r}")

    if truncated:
        lines.append(f"... (truncated at {max_nodes} nodes)")
    return "\n".join(lines)


def parse_bounds(bounds: str) -> tuple[int, int, int, int] | None:
    """Parse a ``[x1,y1][x2,y2]`` bounds string, or return None."""
    m = _BOUNDS_RE.match(bounds or "")
    if not m:
        return None
    return tuple(int(g) for g in m.groups())  # type: ignore[return-value]
