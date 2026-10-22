import os

import psycopg
import pytest

from app.config import settings


def require_test_database_url() -> str:
    """Return the throwaway test database URL, or skip/fail when it is unsafe or missing."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        if os.environ.get("REQUIRE_DB_TESTS") == "1":
            pytest.fail("REQUIRE_DB_TESTS=1 but TEST_DATABASE_URL is not set")
        pytest.skip("set TEST_DATABASE_URL to run database tests")
    if url == settings.database_url:
        pytest.fail("TEST_DATABASE_URL must not be the application database")
    return url


@pytest.fixture
def clean_db():
    """An empty public schema in the test database; everything in it is dropped first."""
    url = require_test_database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    yield url
