"""Engine factory: SQLite (WAL and foreign keys) or PostgreSQL."""

from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings


def resolve_database_url(settings: Settings) -> str:
    """Turn a relative SQLite URL into an absolute one.

    Args:
        settings: Application settings.

    Returns:
        SQLAlchemy database URL safe to open from any working directory.
    """
    url = settings.database_url
    prefix = "sqlite:///"
    if not url.startswith(prefix) or url.startswith("sqlite:///:memory:"):
        return url
    raw = url[len(prefix) :]
    path = Path(raw)
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"{prefix}{path.as_posix()}"


def is_sqlite(url: str) -> bool:
    """Whether a database URL points at SQLite."""
    return url.startswith("sqlite")


def engine_options(url: str) -> dict:
    """Keyword arguments for ``create_engine`` that suit the URL's database.

    Args:
        url: Resolved database URL.

    Returns:
        SQLite allows use across threads; PostgreSQL checks pooled connections first.
    """
    if is_sqlite(url):
        return {"connect_args": {"check_same_thread": False}}
    return {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20}


def make_engine(settings: Settings) -> Engine:
    """Create an engine for the configured database URL.

    Args:
        settings: Application settings.

    Returns:
        Engine; on SQLite, WAL and foreign keys are enabled on each connection.
    """
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    url = resolve_database_url(settings)
    engine = create_engine(url, future=True, **engine_options(url))
    if not is_sqlite(url):
        return engine

    @event.listens_for(engine, "connect")
    def _enable_sqlite(dbapi_connection: object, _: object) -> None:
        """Turn on WAL and foreign keys for a new SQLite connection.

        Args:
            dbapi_connection: DB-API connection object.
            _: Unused connection record.
        """
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        # Reason: overlapping chat writes should wait out a short transaction.
        cursor.execute("PRAGMA busy_timeout=8000")
        cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker:
    """Build a session factory bound to ``engine``.

    Args:
        engine: SQLAlchemy engine.

    Returns:
        Session factory that does not expire objects on commit.
    """
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
