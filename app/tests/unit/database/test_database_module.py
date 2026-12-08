"""Unit tests for app.database module helpers."""

from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import DBAPIError


@pytest.mark.unit
class TestDatabaseModule:
    def test_get_db_yields_and_closes(self) -> None:
        from app.database import get_db

        mock_session = MagicMock()
        with patch("app.database.SessionLocal", return_value=mock_session):
            generator = get_db()
            session = next(generator)
            assert session is mock_session
            generator.close()

        mock_session.close.assert_called_once()

    def test_get_db_rolls_back_on_dbapi_error(self) -> None:
        from app.database import get_db

        mock_session = MagicMock()
        with patch("app.database.SessionLocal", return_value=mock_session):
            generator = get_db()
            next(generator)
            with pytest.raises(DBAPIError):
                generator.throw(DBAPIError("stmt", None, Exception("db")))

        mock_session.rollback.assert_called_once()
        mock_session.close.assert_called_once()

    def test_init_db_creates_tables(self) -> None:
        from app.database import init_db

        with (
            patch("app.database.ensure_postgresql_schemas") as mock_schemas,
            patch("app.database.Base.metadata.create_all") as mock_create_all,
        ):
            init_db()

        mock_schemas.assert_called_once()
        mock_create_all.assert_called_once()
