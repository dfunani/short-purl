"""Integration tests for SessionService — v1 Salesforce journey."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.database.serialisers.sessions import SessionSerialiser
from app.mapping.models.requests.sessions import CreateSessionRequest
from app.mapping.models.responses.sessions import (
    DocumentsStatusResponse,
    SessionResponse,
    SessionStatusSummaryResponse,
)
from app.mapping.types import SessionStatus, SessionType
from app.services.sessions import SessionService
from app.tests.conftest import TEST_SALESFORCE_APPLICATION_ID, TEST_SALESFORCE_MERCHANT_ID
from app.utils.exceptions import SessionNotFoundError


@pytest.mark.integration
class TestV1SessionServiceIntegration:
    """Integration tests for shared session service using Salesforce payloads."""

    @pytest.fixture
    def session_service(self, test_db: Session) -> SessionService:
        return SessionService(test_db, MagicMock(), MagicMock())

    @pytest.fixture
    def session_payload(self) -> CreateSessionRequest:
        return CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id=TEST_SALESFORCE_MERCHANT_ID,
            application_id=TEST_SALESFORCE_APPLICATION_ID,
            session_type=SessionType.SALESFORCE,
            opportunity_id="006TESTOPPORTUNITY",
        )

    def test_create_session_success(
        self,
        test_db: Session,
        session_service: SessionService,
        session_payload: CreateSessionRequest,
    ) -> None:
        result = session_service.create_session(session_payload)

        assert isinstance(result, SessionResponse)
        assert result.partner_id == session_payload.partner_id
        assert result.merchant_id == session_payload.merchant_id
        assert result.application_id == session_payload.application_id
        assert result.session_type == SessionType.SALESFORCE.value
        assert result.status == SessionStatus.CREATED.value
        assert result.otp_channel is None
        assert result.session_id is not None

    def test_get_session_success(
        self,
        test_db: Session,
        session_service: SessionService,
        session_payload: CreateSessionRequest,
    ) -> None:
        created = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created.id  # type: ignore

        result = session_service.get_session(session_id)  # type: ignore

        assert isinstance(result, SessionResponse)
        assert result.session_id == session_id
        assert result.partner_id == session_payload.partner_id

    def test_get_session_not_found(self, test_db: Session, session_service: SessionService) -> None:
        with pytest.raises(SessionNotFoundError):
            session_service.get_session(uuid4())

    def test_get_session_documents_success(
        self,
        test_db: Session,
        session_service: SessionService,
        session_payload: CreateSessionRequest,
    ) -> None:
        created = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created.id  # type: ignore

        from app.mapping.models.sessions import UpdateSessionData

        SessionSerialiser(test_db).update_existing_record(
            session_id,
            UpdateSessionData(
                data={
                    "uploads": [
                        {"id": "1", "name": "doc1.pdf"},
                        {"id": "2", "name": "doc2.pdf"},
                    ],
                    "responses": [{"id": "1", "status": "processed"}],
                }
            ),
        )

        result = session_service.get_session_documents(session_id)  # type: ignore

        assert isinstance(result, DocumentsStatusResponse)
        assert result.uploads["total"] == 2
        assert result.responses["total"] == 1

    def test_get_session_documents_not_found(self, test_db: Session, session_service: SessionService) -> None:
        with pytest.raises(SessionNotFoundError):
            session_service.get_session_documents(uuid4())

    def test_get_session_status_success(
        self,
        test_db: Session,
        session_service: SessionService,
        session_payload: CreateSessionRequest,
    ) -> None:
        created = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created.id  # type: ignore

        result = session_service.get_session_status(session_id)  # type: ignore

        assert isinstance(result, SessionStatusSummaryResponse)
        assert result.status == SessionStatus.CREATED.value
        assert result.documents["uploaded"] == 0
        assert result.documents["processed"] == 0

    def test_get_session_status_with_documents(
        self,
        test_db: Session,
        session_service: SessionService,
        session_payload: CreateSessionRequest,
    ) -> None:
        created = SessionSerialiser(test_db).insert_new_record(session_payload)
        session_id = created.id  # type: ignore

        session_service.update_session(
            session_id,
            data={
                "uploads": [{"id": "1"}, {"id": "2"}],
                "responses": [{"id": "1"}],
            },
            uploads=2,
            responses=1,
        )

        result = session_service.get_session_status(session_id)  # type: ignore

        assert result is not None
        assert result.documents["uploaded"] == 2
        assert result.documents["processed"] == 1

    def test_get_session_status_not_found(self, test_db: Session, session_service: SessionService) -> None:
        with pytest.raises(SessionNotFoundError):
            session_service.get_session_status(uuid4())
