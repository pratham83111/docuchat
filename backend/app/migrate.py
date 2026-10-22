"""Apply numbered SQL migrations from app/migrations, once each, under an advisory lock.

Run with `python -m app.migrate`. Never edit a migration after it has been applied:
add a new NNNN_name.sql file instead.
"""
import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg

from .config import settings

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_FILE_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
# Any process migrating this database takes the same lock, so concurrent startups serialize.
_LOCK_KEY = 4_820_917_356

_CREATE_LEDGER = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


@dataclass(frozen=True)
class Migration:
    version: str
    sql: str
    checksum: str


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    migrations: list[Migration] = []
    seen: dict[str, str] = {}
    for path in sorted(directory.glob("*.sql")):
        match = _FILE_NAME.match(path.name)
        if not match:
            raise ValueError(f"Bad migration file name {path.name}: expected NNNN_name.sql")
        number = match.group(1)
        if number in seen:
            raise ValueError(f"Duplicate migration number {number}: {seen[number]} and {path.name}")
        seen[number] = path.name
        # normalise line endings so Windows and Linux checkouts get the same checksum
        sql = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        migrations.append(Migration(path.stem, sql, hashlib.sha256(sql.encode("utf-8")).hexdigest()))
    return migrations


def plan_migrations(available: list[Migration], applied: dict[str, str]) -> list[Migration]:
    known = {m.version: m for m in available}
    for version, checksum in applied.items():
        if version not in known:
            raise ValueError(f"Applied migration {version} has no file in {MIGRATIONS_DIR.name}/")
        if known[version].checksum != checksum:
            raise ValueError(f"Migration {version} was edited after it was applied (checksum mismatch)")
    return [m for m in available if m.version not in applied]


def apply_migrations(conninfo: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply all pending migrations in one transaction.

    The lock is transaction-scoped so it cannot leak through a transaction-mode pooler (Neon's
    PgBouncer): it is released by the same COMMIT or ROLLBACK that ends the work. A future
    migration that cannot run inside a transaction (e.g. CREATE INDEX CONCURRENTLY) needs its
    own path.
    """
    available = load_migrations(directory)
    with psycopg.connect(conninfo) as conn:
        # fail loudly instead of hanging if another process holds the lock for too long
        conn.execute("SET LOCAL lock_timeout = '5min'")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        conn.execute(_CREATE_LEDGER)
        applied = dict(conn.execute("SELECT version, checksum FROM schema_migrations").fetchall())
        done: list[str] = []
        for migration in plan_migrations(available, applied):
            conn.execute(migration.sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                (migration.version, migration.checksum),
            )
            done.append(migration.version)
        conn.commit()
    return done


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description="Apply pending database migrations.").parse_args(argv)
    applied = apply_migrations(settings.database_url)
    if applied:
        for version in applied:
            print(f"Applied {version}")
    else:
        print("Database is up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
