import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "t" * 48
_base = tempfile.mkdtemp(prefix="downlink-test-")

os.environ.update({
    "HOME": _base,
    "USERPROFILE": _base,
    "DOWNLINK_TOKEN": TOKEN,
    "DOWNLINK_DOWNLOAD_DIR": os.path.join(_base, "Downloads", "Downlink"),
    "DOWNLINK_DATA_DIR": os.path.join(_base, "data"),
})
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402


@pytest.fixture()
def client() -> TestClient:
    main.jobs.clear()
    c = TestClient(main.app)
    c.cookies.set(main.TOKEN_COOKIE, TOKEN)
    return c


@pytest.fixture()
def anonymous_client() -> TestClient:
    return TestClient(main.app)


@pytest.fixture()
def download_root() -> Path:
    root = Path(main.DOWNLOAD_ROOT)
    assert str(root).startswith(_base)
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture()
def cookies_file() -> Path:
    path = Path(main.cookies_path())
    path.unlink(missing_ok=True)
    yield path
    path.unlink(missing_ok=True)
