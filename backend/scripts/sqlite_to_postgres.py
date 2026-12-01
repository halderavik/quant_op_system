"""Copy the SQLite studio database into PostgreSQL, once.

The target is the ``DATABASE_URL`` the app is configured with (backend/.env), which
must be a ``postgresql+psycopg://`` URL. The target database is created if it does
not exist, tables are created from the models, rows are copied table by table in
foreign-key order, and Alembic is stamped at the latest revision.

Usage (from backend/)::

    uv run python scripts/sqlite_to_postgres.py --source ../data/studio.db
    uv run python scripts/sqlite_to_postgres.py --source ../data/studio.db --replace

Without ``--replace`` the copy stops if any target table already has rows.
Credentials are read from settings and never printed.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Integer, String, create_engine, func, insert, inspect, select, text
from sqlalchemy.engine import Engine, make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import engine_options, resolve_database_url  # noqa: E402
from app.models import tables as _tables  # noqa: E402,F401

BATCH = 200


def _ensure_database(url: str) -> None:
    """Create the target database when it is missing."""
    target = make_url(url)
    admin = create_engine(
        target.set(database="postgres"), isolation_level="AUTOCOMMIT", pool_pre_ping=True
    )
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{target.database}"'))
            print(f"Created database {target.database}.")
    admin.dispose()


def _clean(value: Any) -> Any:
    """Make a SQLite value safe for PostgreSQL."""
    if isinstance(value, datetime) and value.tzinfo is None:
        # Reason: SQLite drops the zone; every stored time is UTC.
        return value.replace(tzinfo=UTC)
    if isinstance(value, str) and "\x00" in value:
        return value.replace("\x00", "")
    return value


def _fit(value: Any, limit: int | None, where: str) -> Any:
    """Shorten text longer than its column allows (SQLite never enforced lengths)."""
    if limit and isinstance(value, str) and len(value) > limit:
        print(f"  shortened {where} from {len(value)} to {limit} characters")
        return value[: limit - 1].rstrip() + "…"
    return value


def _copy_table(source: Engine, target: Engine, table: Any) -> int:
    source_columns = {column["name"] for column in inspect(source).get_columns(table.name)}
    columns = [column for column in table.columns if column.name in source_columns]
    limits = {
        column.name: column.type.length
        for column in columns
        if isinstance(column.type, String) and column.type.length
    }
    copied = 0
    with source.connect() as reader, target.begin() as writer:
        result = reader.execution_options(yield_per=BATCH).execute(select(*columns))
        for chunk in result.partitions(BATCH):
            rows = [
                {
                    column.name: _fit(
                        _clean(value), limits.get(column.name), f"{table.name}.{column.name}"
                    )
                    for column, value in zip(columns, row, strict=True)
                }
                for row in chunk
            ]
            writer.execute(insert(table), rows)
            copied += len(rows)
    return copied


def _reset_sequences(target: Engine) -> None:
    """Move integer id sequences past the copied rows."""
    with target.begin() as conn:
        for table in Base.metadata.sorted_tables:
            for column in table.primary_key.columns:
                if isinstance(column.type, Integer) and column.autoincrement is not False:
                    sequence = conn.scalar(
                        text("SELECT pg_get_serial_sequence(:t, :c)"),
                        {"t": table.name, "c": column.name},
                    )
                    if sequence:
                        top = conn.scalar(select(func.max(column))) or 0
                        conn.execute(
                            text("SELECT setval(:s, :v, :called)"),
                            {"s": sequence, "v": max(top, 1), "called": top > 0},
                        )


def _stamp(url: str) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    head = ScriptDirectory.from_config(Config(str(root / "alembic.ini"))).get_current_head()
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) PRIMARY KEY)")
        )
        conn.execute(text("DELETE FROM alembic_version"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": head})
    engine.dispose()
    print(f"Alembic stamped at {head}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="../data/studio.db", help="SQLite file to copy")
    parser.add_argument("--replace", action="store_true", help="empty target tables first")
    args = parser.parse_args()

    settings = get_settings()
    url = resolve_database_url(settings)
    if not url.startswith("postgresql"):
        print("DATABASE_URL in backend/.env is not a PostgreSQL URL; nothing copied.")
        return 1
    source_path = Path(args.source).resolve()
    if not source_path.exists():
        print(f"No SQLite file at {source_path}.")
        return 1

    _ensure_database(url)
    source = create_engine(f"sqlite:///{source_path.as_posix()}")
    target = create_engine(url, **engine_options(url))
    Base.metadata.create_all(target)

    tables = Base.metadata.sorted_tables
    with target.connect() as conn:
        filled = [t.name for t in tables if conn.scalar(select(func.count()).select_from(t))]
    if filled and not args.replace:
        print(f"Target already has rows in: {', '.join(filled)}. Use --replace to overwrite.")
        return 1
    if filled:
        with target.begin() as conn:
            names = ", ".join(f'"{t.name}"' for t in tables)
            conn.execute(text(f"TRUNCATE {names} CASCADE"))

    present = set(inspect(source).get_table_names())
    for table in tables:
        if table.name not in present:
            print(f"{table.name}: not in SQLite, skipped")
            continue
        print(f"{table.name}: {_copy_table(source, target, table)} rows", flush=True)

    _reset_sequences(target)
    _stamp(url)
    with source.connect() as s_conn, target.connect() as t_conn:
        mismatched = [
            t.name
            for t in tables
            if t.name in present
            and s_conn.scalar(select(func.count()).select_from(t))
            != t_conn.scalar(select(func.count()).select_from(t))
        ]
    if mismatched:
        print(f"Row counts differ in: {', '.join(mismatched)}")
        return 1
    print("Done. Row counts match in every table.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
