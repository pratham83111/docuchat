import os

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from app.config import settings


def _database_identity(url: str) -> tuple[str, str, str]:
    """(host, port, dbname) with Neon's '-pooler' host suffix removed, so the pooled and
    direct connection strings of one database compare equal whatever their parameters."""
    params = conninfo_to_dict(url)
    host = params.get("host") or "localhost"
    first, _, rest = host.partition(".")
    host = f"{first.removesuffix('-pooler')}.{rest}" if rest else first.removesuffix("-pooler")
    return host.lower(), str(params.get("port") or 5432), params.get("dbname") or params.get("user") or ""


def require_test_database_url() -> str:
    """Return the throwaway test database URL, or skip/fail when it is unsafe or missing."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        if os.environ.get("REQUIRE_DB_TESTS") == "1":
            pytest.fail("REQUIRE_DB_TESTS=1 but TEST_DATABASE_URL is not set")
        pytest.skip("set TEST_DATABASE_URL to run database tests")
    if settings.database_url and _database_identity(url) == _database_identity(settings.database_url):
        pytest.fail("TEST_DATABASE_URL must not be the application database")
    return url


@pytest.fixture(autouse=True)
def _no_worker(monkeypatch):
    monkeypatch.setattr(settings, "worker_enabled", False)


@pytest.fixture
def clean_db():
    """An empty public schema in the test database; everything in it is dropped first."""
    url = require_test_database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    yield url
