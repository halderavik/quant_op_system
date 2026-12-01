"""Alembic environment. The URL comes from application settings."""

from sqlalchemy import create_engine

from alembic import context
from app.config import get_settings
from app.db.base import Base
from app.db.session import engine_options, resolve_database_url
from app.models import tables as _tables  # noqa: F401

target_metadata = Base.metadata


def run_migrations_online() -> None:
    """Run migrations against the configured database."""
    settings = get_settings()
    url = resolve_database_url(settings)
    engine = create_engine(url, **engine_options(url))
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
