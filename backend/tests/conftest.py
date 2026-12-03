import os
import tempfile
import time
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="qarar-test-"))
os.environ["QARAR_DATABASE_URL"] = f"sqlite:///{_tmp / 'test.db'}"
os.environ["QARAR_SNAPSHOT_DIR"] = str(_tmp / "snapshots")
os.environ["QARAR_AUTH_MODE"] = "dev"
os.environ["QARAR_LLM_BASE_URL"] = ""
os.environ["QARAR_SCHEDULER"] = "off"  # tests drive scheduling.tick() explicitly
os.environ["QARAR_WORM_DIR"] = str(_tmp / "worm")

from fastapi.testclient import TestClient  # noqa: E402

from qarar.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def H(user: str, **extra: str) -> dict[str, str]:
    return {"Authorization": f"Bearer dev:{user}", **extra}


def wait_run(client, run_id: str, user: str = "omar.overseer", timeout: float = 120) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get(f"/api/v1/runs/{run_id}", headers=H(user)).json()
        if r["status"] not in ("queued", "running"):
            return r
        time.sleep(0.2)
    raise TimeoutError(run_id)
