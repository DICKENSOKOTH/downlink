import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_home = tempfile.mkdtemp(prefix="fetchr-test-home-")
os.environ["HOME"] = _home
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend import main  # noqa: E402


@pytest.fixture()
def client() -> TestClient:
    main.jobs.clear()
    main.scheduled.clear()
    main.rate_store.clear()
    return TestClient(main.app)


@pytest.fixture()
def download_root() -> Path:
    root = Path(main.DOWNLOAD_ROOT)
    assert str(root).startswith(_home)
    return root
