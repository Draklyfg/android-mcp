import os
import shutil
import stat
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from android_mcp.adb import AdbClient  # noqa: E402

FAKE_SRC = os.path.join(os.path.dirname(__file__), "fake_adb.py")


@pytest.fixture()
def fake_adb(tmp_path) -> str:
    """Copy the fake adb script to a temp dir and make it executable."""
    dest = tmp_path / "adb"
    shutil.copy(FAKE_SRC, dest)
    dest.chmod(dest.stat().st_mode | stat.S_IEXEC)
    return str(dest)


@pytest.fixture()
def client(fake_adb) -> AdbClient:
    return AdbClient(adb_path=fake_adb)
