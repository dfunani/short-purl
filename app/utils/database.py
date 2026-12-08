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


def get_database_uri(secrets: Secrets) -> sqlalchemy.engine.url.URL:
    db_uri = sqlalchemy.engine.URL.create(
        # Explicit psycopg2: bare "postgresql" can resolve to psycopg (v3), which we do not install.
        drivername="postgresql+psycopg2",
        username=secrets.db_username,
        password=secrets.db_password,
        host=secrets.db_host,
        port=int(secrets.db_port or 5432),
        database=secrets.db_name,
    )
    return db_uri


async def get_health_database_uri() -> URL:
    """SQLAlchemy URI for health checks.

    Built fresh from ``app_secrets`` on each call so the check reflects rotated
    database credentials rather than a value cached at application startup. The
    ``URL`` object preserves passwords containing special characters.
    """
    return get_database_uri(app_secrets)


def check_database_connectivity(db_url: str | URL, timeout_seconds: int = HEALTH_DB_TIMEOUT_SECONDS) -> DatabaseStatus:
    """
    Network connectivity check: new TCP connection (no pool reuse),
    authentication/SSL negotiation, and a round-trip query. All must complete
    within timeout_seconds or the check fails.
    """
    engine = create_engine(
        db_url,
        poolclass=NullPool,
        connect_args={
            "connect_timeout": timeout_seconds,
        },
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
    """Create missing PostgreSQL schemas referenced by ``metadata`` tables (e.g. ``consent``)."""
    insp = inspect(engine)
    existing = set(insp.get_schema_names())
    schemas = {t.schema for t in metadata.tables.values() if t.schema}
    missing = schemas - existing
    if not missing:
        return
    with engine.begin() as conn:
        for schema in sorted(missing):
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
