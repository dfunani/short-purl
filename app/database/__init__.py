from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config.secrets import app_secrets
from app.database.connection_resilience import register_connection_resilience
from app.utils import logger
from app.utils.database import ensure_postgresql_schemas, get_database_uri

SQLALCHEMY_DATABASE_URL = get_database_uri(app_secrets)

engine = create_engine(SQLALCHEMY_DATABASE_URL)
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


def init_db() -> None:
    """Optional: create tables from models (Alembic migrations are the source of truth in deploy)."""
    ensure_postgresql_schemas(engine, Base.metadata)
    Base.metadata.create_all(bind=engine)


# Import all models to register them with Base.metadata
from .models import *  # noqa
