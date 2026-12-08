from collections.abc import Generator

from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config.secrets import app_secrets
from app.database.connection_resilience import register_connection_resilience
from app.utils import logger
from app.utils.database import (
    ensure_postgresql_schemas,
    ensure_sqlite_data_dir,
    get_database_uri,
)

ensure_sqlite_data_dir()
SQLALCHEMY_DATABASE_URL = get_database_uri(app_secrets)

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
)
register_connection_resilience(engine)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db() -> Generator[Session]:
    db = SessionLocal()
    try:
        yield db
    except DBAPIError as e:
        logger.error("Database error", error=str(e))
        db.rollback()
        raise e
    finally:
        db.close()


def _sqlite_schema_outdated() -> bool:
    """Return True when any mapped table is missing model columns in SQLite."""
    if engine.dialect.name != "sqlite":
        return False

    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    for table in Base.metadata.tables.values():
        if table.name not in existing_tables:
            continue
        existing_columns = {column["name"] for column in insp.get_columns(table.name)}
        model_columns = {column.name for column in table.columns}
        if not model_columns.issubset(existing_columns):
            return True
    return False


def init_db() -> None:
    """Create tables from models. For local SQLite, recreate when columns drift."""
    ensure_sqlite_data_dir()
    ensure_postgresql_schemas(engine, Base.metadata)

    if _sqlite_schema_outdated():
        logger.warning("SQLite schema out of date; recreating tables from models")
        Base.metadata.drop_all(bind=engine)

    Base.metadata.create_all(bind=engine)


# Import all models to register them with Base.metadata
from .models import *  # noqa
