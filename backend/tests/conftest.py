"""pytest 环境：在导入 src 之前固定本地 SQLite / 产物目录，不依赖 Docker、MySQL、Redis。"""
import os
import tempfile
import pathlib

_SANDBOX = pathlib.Path(tempfile.mkdtemp(prefix="spool-pytest-"))
(_SANDBOX / "artifacts").mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_SANDBOX / 'pytest.db'}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("JWT_SECRET", "pytest-secret-key-at-least-32-characters-long")
os.environ.setdefault("JWT_ISSUER", "pytest-spool")
os.environ.setdefault("ARTIFACTS_DIR", str(_SANDBOX / "artifacts"))
os.environ.setdefault("SEED_DEMO", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from migrations.bootstrap import migrate  # noqa: E402
from src.config.settings import Session, engine  # noqa: E402
from src.main import app  # noqa: E402
from src.models.account import Account  # noqa: E402
from src.utils.passwords import hash_password  # noqa: E402

ANALYST_EMAIL = "analyst@pytest.local"
REVIEWER_EMAIL = "reviewer@pytest.local"
VIEWER_EMAIL = "viewer@pytest.local"
PASSWORD = "Pytest-pass-2026"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    migrate(engine)
    with Session.begin() as db:
        for email, role in (
            (ANALYST_EMAIL, "analyst"),
            (REVIEWER_EMAIL, "reviewer"),
            (VIEWER_EMAIL, "viewer"),
        ):
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role, password_hash=hash_password(PASSWORD)))
    yield


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def login(client, email=ANALYST_EMAIL, password=PASSWORD):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture()
def analyst_headers(client):
    return login(client, ANALYST_EMAIL)


@pytest.fixture()
def reviewer_headers(client):
    return login(client, REVIEWER_EMAIL)


@pytest.fixture()
def viewer_headers(client):
    return login(client, VIEWER_EMAIL)


def drain_worker(max_jobs=20):
    """同步执行所有已排队计算单（绕过 Redis/后台线程）。"""
    from src.services.executor import claim, execute

    processed = []
    for _ in range(max_jobs):
        job = claim()
        if job is None:
            break
        execute(job)
        processed.append(job[0])
    return processed
