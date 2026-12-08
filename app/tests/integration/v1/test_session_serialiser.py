"""Integration tests for SessionSerialiser using real database.

These tests use a real test database (like feba pattern) to test
database operations end-to-end. They are slower but provide better confidence.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config.secrets import app_secrets
from app.database import SessionLocal
from app.database.models.sessions import Session as SessionModel
from app.database.serialisers.sessions import SessionSerialiser
from app.mapping.models.requests.sessions import CreateSessionRequest
from app.mapping.models.sessions import UpdateSessionData
from app.mapping.types import OTPChannel, SessionStatus, SessionType
from app.tests.conftest import (
    TEST_SALESFORCE_APPLICATION_ID,
    TEST_SALESFORCE_MERCHANT_ID,
)
from app.utils.exceptions import SessionNotFoundError


@pytest.mark.integration
class TestV1SessionSerialiserIntegration:
    """Integration tests for SessionSerialiser — v1 Salesforce payloads."""

    @pytest.fixture
    def session_payload(self) -> CreateSessionRequest:
        return CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id=TEST_SALESFORCE_MERCHANT_ID,
            application_id=TEST_SALESFORCE_APPLICATION_ID,
            session_type=SessionType.SALESFORCE,
            opportunity_id="006TESTOPPORTUNITY",
        )

    def test_get_existing_data_success(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test successful data retrieval with real database"""
        # Arrange - Insert a session first
        created_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created_session.id  # type: ignore

        # Act
        result = SessionSerialiser(test_db).get_existing_data(session_id)  # type: ignore

        # Assert
        assert result is not None
        assert result.id == session_id  # type: ignore
        assert bool(result.partner_id == session_payload.partner_id)
        assert bool(result.merchant_id == session_payload.merchant_id)
        assert bool(result.application_id == session_payload.application_id)

    def test_get_existing_data_not_found(self, test_db: Session):
        """Test data retrieval when record not found"""
        # Arrange - Use a non-existent UUID
        non_existent_id = uuid4()

        # Act
        result = SessionSerialiser(test_db).get_existing_data(non_existent_id)  # type: ignore

        # Assert
        assert result is None

    def test_insert_new_record_success(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test successful record insertion"""
        # Act
        result = SessionSerialiser(test_db).insert_new_record(session_payload)

        # Assert
        assert result is not None
        assert isinstance(result, SessionModel)
        assert result.partner_id == session_payload.partner_id  # type: ignore
        assert result.merchant_id == session_payload.merchant_id  # type: ignore
        assert result.application_id == session_payload.application_id  # type: ignore
        assert result.session_type == session_payload.session_type.value  # type: ignore
        assert result.status == SessionStatus.CREATED.value  # type: ignore
        assert result.otp_channel is None  # type: ignore
        assert result.id is not None  # type: ignore
        assert result.created_at is not None  # type: ignore
        assert result.updated_at is not None

    def test_insert_new_record_returns_existing_if_duplicate(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test that inserting duplicate session returns existing record"""
        # Arrange - Insert first session
        first_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        first_id = first_session.id  # type: ignore

        # Act - Try to insert same session again (within 24 hours)
        second_session = SessionSerialiser(test_db).insert_new_record(session_payload)

        # Assert - Should return the same session
        assert second_session.id == first_id  # type: ignore

    def test_insert_new_record_updates_otp_channel_on_duplicate(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        first_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        first_id = first_session.id  # type: ignore
        assert first_session.otp_channel is None  # type: ignore

        session_payload.otp_channel = OTPChannel.WHATSAPP
        second_session = SessionSerialiser(test_db).insert_new_record(session_payload)

        assert second_session.id == first_id  # type: ignore
        assert second_session.otp_channel == OTPChannel.WHATSAPP.value  # type: ignore

    def test_insert_new_record_omitted_channel_keeps_existing_whatsapp(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        session_payload.otp_channel = OTPChannel.WHATSAPP
        first_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        first_id = first_session.id  # type: ignore

        session_payload.otp_channel = None
        second_session = SessionSerialiser(test_db).insert_new_record(session_payload)

        assert second_session.id == first_id  # type: ignore
        assert second_session.otp_channel == OTPChannel.WHATSAPP.value  # type: ignore

    def test_insert_new_record_allows_duplicate_after_24_hours(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test that duplicate sessions are allowed after the TTL window"""
        # Arrange - Insert first session
        first_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        first_id = first_session.id  # type: ignore

        # Age the record past the TTL window via a direct UPDATE on a separate
        # session so the change is committed independently of the test session.
        old_time = datetime.now(UTC) - timedelta(
            minutes=(app_secrets.session_ttl or 43200) + 1
        )
        with SessionLocal() as session:
            session.execute(
                update(SessionModel)
                .where(SessionModel.id == first_id)
                .values(created_at=old_time)
            )
            session.commit()
        test_db.expire_all()

        # Act - Try to insert same session again
        second_session = SessionSerialiser(test_db).insert_new_record(session_payload)

        # Assert - Should create a new session
        assert second_session.id != first_id  # type: ignore

    def test_update_existing_record_success(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test successful record update"""
        # Arrange - Create a session first
        created_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created_session.id  # type: ignore

        update_request = UpdateSessionData(
            status=SessionStatus.IN_PROGRESS.value,
            uploads=5,
            responses=3,
        )

        # Act
        result = SessionSerialiser(test_db).update_existing_record(session_id, update_request)  # type: ignore

        # Assert
        assert result is not None
        assert result.id == session_id  # type: ignore
        assert result.status == SessionStatus.IN_PROGRESS.value  # type: ignore
        assert result.uploads == 5  # type: ignore
        assert result.responses == 3  # type: ignore

    def test_update_existing_record_not_found(self, test_db: Session):
        """Test record update when record not found"""
        # Arrange
        non_existent_id = uuid4()
        update_request = UpdateSessionData(status=SessionStatus.CREATED.value)

        # Act & Assert
        with pytest.raises(SessionNotFoundError) as exc_info:
            SessionSerialiser(test_db).update_existing_record(non_existent_id, update_request)  # type: ignore
        assert "not found" in str(exc_info.value).lower()

    def test_update_existing_record_partial_update(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test that partial updates work correctly"""
        # Arrange - Create a session first
        created_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created_session.id  # type: ignore

        # Update only status
        update_request = UpdateSessionData(status=SessionStatus.IN_PROGRESS.value)

        # Act
        result = SessionSerialiser(test_db).update_existing_record(session_id, update_request)  # type: ignore

        # Assert
        assert result.status == SessionStatus.IN_PROGRESS.value  # type: ignore
        assert result.uploads == created_session.uploads  # type: ignore

    def test_delete_existing_record_success(
        self,
        test_db: Session,
        session_payload: CreateSessionRequest,
    ):
        """Test successful record deletion"""
        # Arrange - Create a session first
        created_session = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created_session.id  # type: ignore

        # Act
        result = SessionSerialiser(test_db).delete_existing_record(session_id)  # type: ignore

        # Assert
        assert result is not None
        assert result.id == session_id  # type: ignore

        # Verify it's actually deleted
        deleted = SessionSerialiser(test_db).get_existing_data(session_id)  # type: ignore
        assert deleted is None

    def test_delete_existing_record_not_found(self, test_db: Session):
        """Test record deletion when record not found"""
        # Arrange
        non_existent_id = uuid4()

        # Act & Assert
        with pytest.raises(SessionNotFoundError) as exc_info:
            SessionSerialiser(test_db).delete_existing_record(non_existent_id)  # type: ignore
        assert "not found" in str(exc_info.value).lower()
