"""Unit tests for database utility helpers."""

import asyncio
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest
from sqlalchemy import Column, Integer
from sqlalchemy.schema import MetaData, Table

from app.mapping.types import DatabaseStatus
from app.utils.database import (
    check_database_connectivity,
    ensure_postgresql_schemas,
    get_database_uri,
    get_health_database_uri,
)


@pytest.mark.unit
class TestDatabaseUtils:
    def test_get_database_uri(self) -> None:
        secrets = MagicMock()
        secrets.db_username = "user"
        secrets.db_password = "pass"
        secrets.db_host = "localhost"
        secrets.db_port = 5432
        secrets.db_name = "db"

        uri = get_database_uri(secrets)

        assert uri.drivername == "sqlite"
        assert uri.database is not None
        assert Path(uri.database).name == "db.db"
        assert Path(uri.database).parent.name == "data"

    def test_get_health_database_uri(self) -> None:
        with patch("app.utils.database.app_secrets") as mock_secrets:
            mock_secrets.db_username = "u"
            mock_secrets.db_password = "p"
            mock_secrets.db_host = "localhost"
            mock_secrets.db_port = 5432
            mock_secrets.db_name = "db"
            uri = asyncio.run(get_health_database_uri())

        assert uri.drivername == "sqlite"
        assert uri.database is not None
        assert Path(uri.database).name == "db.db"

    def test_check_database_connectivity_success(self) -> None:
        conn = MagicMock()
        conn_cm = MagicMock()
        conn_cm.__enter__.return_value = conn
        conn_cm.__exit__.return_value = False
        engine = Mock()
        engine.connect.return_value = conn_cm
        engine.dispose = Mock()

        with patch("app.utils.database.create_engine", return_value=engine) as mock_create:
            result = check_database_connectivity("sqlite:///./data/db.db")

        assert result == DatabaseStatus.CONNECTED
        engine.dispose.assert_called_once()
        mock_create.assert_called_once()
        assert mock_create.call_args.kwargs["connect_args"] == {
            "check_same_thread": False
        }

    def test_ensure_postgresql_schemas_noop_for_sqlite(self) -> None:
        metadata = MetaData(schema="consent")
        Table("sessions", metadata, Column("id", Integer), schema="consent")

        engine = MagicMock()
        engine.dialect.name = "sqlite"

        ensure_postgresql_schemas(engine, metadata)

        engine.begin.assert_not_called()

    def test_ensure_postgresql_schemas_creates_missing(self) -> None:
        metadata = MetaData(schema="consent")
        Table("sessions", metadata, Column("id", Integer), schema="consent")

        engine = MagicMock()
        engine.dialect.name = "postgresql"
        insp = MagicMock()
        insp.get_schema_names.return_value = ["public"]
        conn = MagicMock()
        begin_cm = MagicMock()
        begin_cm.__enter__.return_value = conn
        begin_cm.__exit__.return_value = False
        engine.begin.return_value = begin_cm

        with patch("app.utils.database.inspect", return_value=insp):
            ensure_postgresql_schemas(engine, metadata)

        conn.execute.assert_called_once()

    def test_ensure_postgresql_schemas_noop_when_present(self) -> None:
        metadata = MetaData(schema="consent")
        Table("sessions", metadata, Column("id", Integer), schema="consent")

        engine = MagicMock()
        engine.dialect.name = "postgresql"
        insp = MagicMock()
        insp.get_schema_names.return_value = ["public", "consent"]

        with patch("app.utils.database.inspect", return_value=insp):
            ensure_postgresql_schemas(engine, metadata)

        engine.begin.assert_not_called()
