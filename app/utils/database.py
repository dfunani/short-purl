from pathlib import Path

import sqlalchemy
from sqlalchemy import NullPool, create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import URL
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.schema import MetaData

from app.config import HEALTH_DB_TIMEOUT_SECONDS
from app.config.secrets import app_secrets
from app.mapping.models.secrets import Secrets
from app.mapping.types import DatabaseStatus
from app.utils import logger

SQLITE_DATA_DIR = Path("data")


def get_sqlite_database_path(secrets: Secrets) -> Path:
    """Local SQLite file path derived from ``secrets.db_name``."""
    return SQLITE_DATA_DIR / f"{secrets.db_name}.db"


def ensure_sqlite_data_dir() -> None:
    """Create the SQLite data directory if it does not exist."""
    SQLITE_DATA_DIR.mkdir(parents=True, exist_ok=True)


def get_database_uri(secrets: Secrets) -> sqlalchemy.engine.url.URL:
    ensure_sqlite_data_dir()
    db_path = get_sqlite_database_path(secrets).resolve()
    return sqlalchemy.engine.URL.create(
        drivername="sqlite",
        database=str(db_path),
    )


async def get_health_database_uri() -> URL:
    """SQLAlchemy URI for health checks.

    Built fresh from ``app_secrets`` on each call so the check reflects the
    current SQLite database path rather than a value cached at application
    startup.
    """
    return get_database_uri(app_secrets)


def check_database_connectivity(
    db_url: str | URL, timeout_seconds: int = HEALTH_DB_TIMEOUT_SECONDS
) -> DatabaseStatus:
    """
    Connectivity check: open a connection (no pool reuse) and run a round-trip
    query. ``timeout_seconds`` is retained for API compatibility; SQLite does
    not use a TCP connect timeout.
    """
    _ = timeout_seconds
    engine = create_engine(
        db_url,
        poolclass=NullPool,
        connect_args={"check_same_thread": False},
    )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return DatabaseStatus.CONNECTED
    except (OperationalError, DBAPIError) as e:
        logger.error(f"Database connectivity check failed: {e}")
        return DatabaseStatus.DISCONNECTED
    except Exception as e:
        logger.exception(f"Unexpected error during database connectivity check: {e}")
        return DatabaseStatus.DISCONNECTED
    finally:
        engine.dispose()


def ensure_postgresql_schemas(engine: Engine, metadata: MetaData) -> None:
    """Create missing PostgreSQL schemas referenced by ``metadata`` tables.

    No-op for SQLite (schemas are not used).
    """
    if engine.dialect.name == "sqlite":
        return

    insp = inspect(engine)
    existing = set(insp.get_schema_names())
    schemas = {t.schema for t in metadata.tables.values() if t.schema}
    missing = schemas - existing
    if not missing:
        return
    with engine.begin() as conn:
        for schema in sorted(missing):
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
