import contextlib
import threading
from types import SimpleNamespace

import psycopg
import pytest

from app import migrate
from app.config import settings
from app.migrate import Migration, apply_migrations, load_migrations, plan_migrations
from conftest import require_test_database_url


def _write(directory, name, sql="SELECT 1;", newline="\n"):
    path = directory / name
    path.write_bytes(sql.replace("\n", newline).encode("utf-8"))
    return path


# --- loading and planning (no database) ---

def test_load_sorts_by_version(tmp_path):
    _write(tmp_path, "0002_second.sql")
    _write(tmp_path, "0001_first.sql")
    assert [m.version for m in load_migrations(tmp_path)] == ["0001_first", "0002_second"]


def test_load_rejects_bad_file_name(tmp_path):
    _write(tmp_path, "1_x.sql")
    with pytest.raises(ValueError, match="1_x.sql"):
        load_migrations(tmp_path)


def test_load_rejects_duplicate_prefix(tmp_path):
    _write(tmp_path, "0001_a.sql")
    _write(tmp_path, "0001_b.sql")
    with pytest.raises(ValueError, match="0001"):
        load_migrations(tmp_path)


def test_checksum_ignores_line_endings(tmp_path):
    lf_dir, crlf_dir = tmp_path / "lf", tmp_path / "crlf"
    lf_dir.mkdir()
    crlf_dir.mkdir()
    sql = "CREATE TABLE t (id int);\nCREATE INDEX i ON t (id);\n"
    _write(lf_dir, "0001_t.sql", sql, "\n")
    _write(crlf_dir, "0001_t.sql", sql, "\r\n")
    assert load_migrations(lf_dir)[0].checksum == load_migrations(crlf_dir)[0].checksum


def test_plan_returns_only_pending():
    a, b = Migration("0001_a", "x", "ca"), Migration("0002_b", "y", "cb")
    assert plan_migrations([a, b], {"0001_a": "ca"}) == [b]


def test_plan_rejects_changed_checksum():
    a = Migration("0001_a", "x", "new")
    with pytest.raises(ValueError, match="0001_a"):
        plan_migrations([a], {"0001_a": "old"})


def test_plan_rejects_unknown_applied_version():
    a = Migration("0001_a", "x", "ca")
    with pytest.raises(ValueError, match="0009_gone"):
        plan_migrations([a], {"0001_a": "ca", "0009_gone": "cg"})


def test_apply_holds_a_transaction_scoped_lock(monkeypatch, tmp_path):
    # Behind a transaction-mode pooler a session lock can land on one backend and the unlock on
    # another; the lock must live and die with the single transaction that applies migrations.
    _write(tmp_path, "0001_a.sql", "CREATE TABLE a (id int);")
    executed: list[str] = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            executed.append(" ".join(sql.split()))
            return SimpleNamespace(fetchall=lambda: [])

        def transaction(self):
            return contextlib.nullcontext()

        def commit(self):
            executed.append("COMMIT")

    monkeypatch.setattr(migrate.psycopg, "connect", lambda *args, **kwargs: FakeConnection())

    assert apply_migrations("postgresql://unused", tmp_path) == ["0001_a"]

    lock_at = next(i for i, s in enumerate(executed) if "pg_advisory_xact_lock" in s)
    assert lock_at < executed.index("CREATE TABLE a (id int);")
    assert not any("pg_advisory_lock(" in s or "pg_advisory_unlock" in s for s in executed)
    assert executed[-1] == "COMMIT"


def test_repo_migrations_load():
    versions = [m.version for m in load_migrations()]
    assert versions[0] == "0001_initial"


# --- test-database guard ---

def test_guard_refuses_production_url(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://same@host/db")
    monkeypatch.setattr(settings, "database_url", "postgresql://same@host/db")
    with pytest.raises(pytest.fail.Exception, match="must not be the application database"):
        require_test_database_url()


NEON_POOLER = "postgresql://u:p@ep-cool-1-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require"
NEON_DIRECT = ("postgresql://u:p@ep-cool-1.us-east-2.aws.neon.tech/neondb"
               "?channel_binding=require&sslmode=require")


def test_guard_refuses_same_database_via_direct_host(monkeypatch):
    monkeypatch.setattr(settings, "database_url", NEON_POOLER)
    monkeypatch.setenv("TEST_DATABASE_URL", NEON_DIRECT)
    with pytest.raises(pytest.fail.Exception, match="must not be the application database"):
        require_test_database_url()


def test_guard_allows_other_database_on_same_host(monkeypatch):
    other = NEON_DIRECT.replace("/neondb?", "/docuchat_test?")
    monkeypatch.setattr(settings, "database_url", NEON_POOLER)
    monkeypatch.setenv("TEST_DATABASE_URL", other)
    assert require_test_database_url() == other


def test_guard_skips_or_fails_without_test_url(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("REQUIRE_DB_TESTS", raising=False)
    with pytest.raises(pytest.skip.Exception):
        require_test_database_url()
    monkeypatch.setenv("REQUIRE_DB_TESTS", "1")
    with pytest.raises(pytest.fail.Exception):
        require_test_database_url()


# --- against a real Postgres with pgvector (TEST_DATABASE_URL) ---

def _versions(url):
    with psycopg.connect(url) as conn:
        return [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]


def test_applies_all_on_empty_db(clean_db):
    expected = [m.version for m in load_migrations()]
    assert apply_migrations(clean_db) == expected
    assert _versions(clean_db) == expected
    with psycopg.connect(clean_db) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"documents", "chunks", "schema_migrations"} <= tables


def test_second_apply_is_noop(clean_db):
    apply_migrations(clean_db)
    assert apply_migrations(clean_db) == []


def test_adopts_legacy_schema_without_data_loss(clean_db):
    legacy_sql = (migrate.MIGRATIONS_DIR / "0001_initial.sql").read_text(encoding="utf-8")
    with psycopg.connect(clean_db, autocommit=True) as conn:
        conn.execute(legacy_sql)
        conn.execute("INSERT INTO documents (id, name) VALUES ('legacy', 'old.pdf')")
    applied = apply_migrations(clean_db)
    assert applied[0] == "0001_initial"
    with psycopg.connect(clean_db) as conn:
        assert conn.execute("SELECT name FROM documents WHERE id = 'legacy'").fetchone() == ("old.pdf",)


def test_concurrent_apply_is_safe(clean_db):
    errors: list[BaseException] = []

    def worker():
        try:
            apply_migrations(clean_db)
        except BaseException as e:  # noqa: BLE001 - surface any failure to the assertion
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert _versions(clean_db) == [m.version for m in load_migrations()]
