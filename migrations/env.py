import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Add the app directory to the path so we can import app modules
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Import app database configuration
from app.config.secrets import app_secrets
from app.database import Base

# Import all models to ensure they're registered with Base.metadata
from app.database.models import *  # noqa
from app.utils.database import get_database_uri

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the database URL from app configuration
# This allows alembic to use the same database connection as the app
# Convert URL object to string format that SQLAlchemy expects
db_uri = get_database_uri(app_secrets)
if hasattr(db_uri, "render_as_string"):
    db_url = db_uri.render_as_string(hide_password=False)
else:
    db_url = str(db_uri)
# Alembic stores values through ConfigParser; unescaped "%" is treated as
# interpolation syntax and breaks for URL-encoded credentials.
config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    # Use the engine from the app's database configuration
    # or create one from config if needed
    url = config.get_main_option("sqlalchemy.url")
    if url:
        # Create engine from URL string
        from sqlalchemy import create_engine

        connectable = create_engine(url, poolclass=pool.NullPool)
    else:
        # Fallback to engine_from_config if URL not set
        connectable = engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
        )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, include_schemas=True)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
