"""Unit tests for SessionService.

This module tests the SessionService class methods:
- create_session
- get_session
- get_session_documents
- get_session_status
- get_session_offer
- invoke_send_otp
"""

from datetime import datetime, timedelta
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import pytest

from app.database.models.sessions import Session as SessionModel
from app.mapping.models.requests.sessions import CreateSessionRequest, EvaluateSessionRequest
from app.mapping.models.responses.sessions import (
    DocumentsStatusResponse,
    OfferResponse,
    SessionAnalyticsResponse,
    SessionPreExistingRecordsResponse,
    SessionResponse,
    SessionStatusSummaryResponse,
)
from app.mapping.types import OTPChannel, SessionStatus, SessionType
from app.services.sessions import SessionService
from app.tests.conftest import build_test_session_response
from app.utils.exceptions import OfferNotFoundError, OrchestratorServiceError, SessionNotFoundError


@pytest.mark.unit
class TestSessionService:
    """Test class for SessionService"""

    @pytest.fixture
    def session_id(self):
        """Generate a test UUID"""
        return uuid4()

    @pytest.fixture
    def partner_id(self):
        """Generate a test partner UUID"""
        return uuid4()

    @pytest.fixture
    def create_session_request(self, partner_id: UUID) -> CreateSessionRequest:
        """Create sample CreateSessionRequest"""
        from app.mapping.types import SessionType

        return CreateSessionRequest(
            partner_id=partner_id,
            merchant_id="Test Merchant",
            application_id="Test Application",
            session_type=SessionType.SALESFORCE,
            opportunity_id="006TESTOPPORTUNITY",
            consent={
                "terms_and_conditions": "accepted",
                "privacy_policy": "accepted",
                "marketing_communications": "accepted",
            },
        )

    @pytest.fixture
    def session_model(self, session_id: UUID, partner_id: UUID) -> SessionModel:
        """Create sample Session model"""
        session = SessionModel()
        session.id = session_id  # type: ignore
        session.partner_id = partner_id  # type: ignore
        session.merchant_id = "Test Merchant"  # type: ignore
        session.application_id = "Test Application"  # type: ignore
        session.session_type = SessionType.FAAS.value  # type: ignore
        session.status = SessionStatus.CREATED.value  # type: ignore
        session.uploads = 0  # type: ignore
        session.responses = 0  # type: ignore
        session.data = {"uploads": [], "responses": []}  # type: ignore
        session.decision = None  # type: ignore
        session.offer = None  # type: ignore
        session.merchant = None  # type: ignore
        session.bureau = None  # type: ignore
        session.pre_existing_records = None  # type: ignore
        session.otp = {"verified_at": datetime.now().isoformat()}  # type: ignore
        session.otp_channel = None  # type: ignore
        session.consent = None  # type: ignore
        session.created_at = datetime.now()  # type: ignore
        session.updated_at = datetime.now()  # type: ignore
        return session

    @patch("app.services.sessions.SessionSerialiser")
    def test_create_session_success(
        self,
        mock_serialiser_class: Mock,
        create_session_request: CreateSessionRequest,
        session_model: SessionModel,
    ):
        """Test successful session creation"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.insert_new_record.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.create_session(create_session_request)

        # Assert
        assert isinstance(result, SessionResponse)
        assert result.session_id == session_model.id
        assert result.partner_id == session_model.partner_id
        assert result.merchant_id == session_model.merchant_id
        assert result.application_id == session_model.application_id
        assert result.status == session_model.status
        assert result.otp_channel == session_model.otp_channel
        mock_serialiser.insert_new_record.assert_called_once_with(create_session_request)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_success(self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel):
        """Test successful session retrieval"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session(session_id)

        # Assert
        assert isinstance(result, SessionResponse)
        assert result.session_id == session_model.id
        assert result.partner_id == session_model.partner_id
        mock_serialiser.get_existing_data.assert_called_once_with(session_id, lock=False)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_not_found(self, mock_serialiser_class: Mock, session_id: UUID):
        """Test session retrieval when not found"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = None

        # Act / Assert
        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(SessionNotFoundError):
            service.get_session(session_id)

        mock_serialiser.get_existing_data.assert_called_once_with(session_id, lock=False)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_documents_success(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test successful document status retrieval"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_documents(session_id)

        # Assert
        assert isinstance(result, DocumentsStatusResponse)
        assert result.session_id == session_id
        assert "total" in result.uploads
        assert "data" in result.uploads
        assert "total" in result.responses
        assert "data" in result.responses
        assert result.uploads["total"] == 0
        assert result.responses["total"] == 0

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_documents_with_data(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test document status retrieval with document data"""
        # Arrange
        session_model.data = {  # type: ignore
            "uploads": [{"id": "1", "name": "doc1.pdf"}],
            "responses": [{"id": "1", "status": "processed"}],
        }
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_documents(session_id)

        # Assert
        assert isinstance(result, DocumentsStatusResponse)
        assert result.uploads["total"] == 1
        assert result.responses["total"] == 1
        assert len(result.uploads["data"]) == 1
        assert len(result.responses["data"]) == 1

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_documents_not_found(self, mock_serialiser_class: Mock, session_id: UUID):
        """Test document status retrieval when session not found"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = None

        # Act / Assert
        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(SessionNotFoundError):
            service.get_session_documents(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_status_success(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test successful status summary retrieval"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_status(session_id)

        # Assert
        assert isinstance(result, SessionStatusSummaryResponse)
        assert result.session_id == session_id
        assert result.status == session_model.status
        assert "uploaded" in result.documents
        assert "processed" in result.documents
        assert result.documents["uploaded"] == 0
        assert result.documents["processed"] == 0

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_status_with_documents(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test status summary retrieval with document data"""
        # Arrange
        session_model.data = {  # type: ignore
            "uploads": [{"id": "1"}, {"id": "2"}],
            "responses": [{"id": "1"}],
        }
        session_model.uploads = 2  # type: ignore
        session_model.responses = 1  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_status(session_id)

        # Assert
        assert result.documents["uploaded"] == 2  # type: ignore
        assert result.documents["processed"] == 1  # type: ignore

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_status_not_found(self, mock_serialiser_class: Mock, session_id: UUID):
        """Test status summary retrieval when session not found"""
        # Arrange
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = None

        # Act / Assert
        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(SessionNotFoundError):
            service.get_session_status(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_success(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test successful offer retrieval when offer is ready"""
        # Arrange
        offer_id = str(uuid4())
        expires_at = datetime.now() + timedelta(days=30)
        session_model.offer = {  # type: ignore
            "offer_id": offer_id,
            "url": "https://example.com/offers/offer",
            "category": "Pre-Approved",
            "amount": 1000,
            "expires_at": expires_at,
            "readvance": False,
        }
        session_model.status = SessionStatus.COMPLETED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_offer(session_id)

        # Assert
        assert isinstance(result, OfferResponse)
        assert result.session_id == session_id
        assert result.offer_id == offer_id
        assert result.status == SessionStatus.COMPLETED.value

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_with_category(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test offer retrieval with a category."""
        # Arrange
        offer_id = str(uuid4())
        expires_at = datetime.now() + timedelta(days=30)
        session_model.offer = {  # type: ignore
            "offer_id": offer_id,
            "url": "https://example.com/offers/offer",
            "category": "Subject To - Financial Data",
            "amount": 1000,
            "expires_at": expires_at,
            "readvance": False,
        }
        session_model.status = SessionStatus.COMPLETED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        # Act
        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_offer(session_id)

        # Assert
        assert isinstance(result, OfferResponse)
        assert result.session_id == session_id
        assert result.offer_id == offer_id
        assert result.status == SessionStatus.COMPLETED.value

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_not_ready_no_offer_id(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test offer retrieval when offer_id is None"""
        session_model.status = SessionStatus.CREATED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(OfferNotFoundError):
            service.get_session_offer(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_not_ready_wrong_status(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test offer retrieval when offer payload is missing"""
        session_model.status = SessionStatus.CREATED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(OfferNotFoundError):
            service.get_session_offer(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_not_found(self, mock_serialiser_class: Mock, session_id: UUID):
        """Test offer retrieval when session not found"""
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = None

        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(SessionNotFoundError):
            service.get_session_offer(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_missing_merchant_id_raises(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test offer retrieval when offer exists but merchant_id is missing"""
        session_model.offer = {"offer_id": str(uuid4())}  # type: ignore
        session_model.merchant_id = None  # type: ignore
        session_model.status = SessionStatus.COMPLETED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(OrchestratorServiceError, match="Merchant ID not found"):
            service.get_session_offer(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_invalid_payload_raises_offer_not_found(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test offer retrieval when offer payload fails OfferResponse validation"""
        session_model.offer = {"bad": True}  # type: ignore
        session_model.status = SessionStatus.COMPLETED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(OfferNotFoundError):
            service.get_session_offer(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_pre_existing_records_success(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test successful pre-existing records retrieval"""
        records = {"RC-026815": {"account": {}, "offer": None}}
        session_model.pre_existing_records = records  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_pre_existing_records(session_id)

        assert isinstance(result, SessionPreExistingRecordsResponse)
        assert result.session_id == session_id
        assert result.merchant_id == session_model.merchant_id
        assert result.status == session_model.status
        assert result.pre_existing_records == records

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_pre_existing_records_missing_merchant_id_raises(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        """Test pre-existing records retrieval when merchant_id is missing"""
        session_model.merchant_id = None  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        with pytest.raises(SessionNotFoundError, match="Merchant ID not found"):
            service.get_session_pre_existing_records(session_id)

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_analytics_extracts_glc_and_ga4_from_consent(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ) -> None:
        session_model.consent = {  # type: ignore
            "gcl_id": "GLC-123",
            "ga4_id": "G-ABCDEF",
            "accepted": "true",
        }
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        result = SessionService(Mock(), Mock(), Mock()).get_session_analytics(session_id)

        assert isinstance(result, SessionAnalyticsResponse)
        assert result.session_id == session_id
        assert result.gcl_id == "GLC-123"
        assert result.ga4_id == "G-ABCDEF"

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_analytics_missing_consent_returns_null_ids(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ) -> None:
        session_model.consent = None  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        result = SessionService(Mock(), Mock(), Mock()).get_session_analytics(session_id)

        assert result.session_id == session_id
        assert result.gcl_id is None
        assert result.ga4_id is None

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_analytics_partial_consent_fields(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ) -> None:
        session_model.consent = {"gcl_id": "GLC-ONLY"}  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        result = SessionService(Mock(), Mock(), Mock()).get_session_analytics(session_id)

        assert result.gcl_id == "GLC-ONLY"
        assert result.ga4_id is None

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_analytics_not_found(self, mock_serialiser_class: Mock, session_id: UUID) -> None:
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = None

        with pytest.raises(SessionNotFoundError):
            SessionService(Mock(), Mock(), Mock()).get_session_analytics(session_id)

    def test_get_analytics_reads_ids_from_consent(self) -> None:
        session = build_test_session_response(
            data={"uploads": [], "responses": [], "gcl_id": "ignored", "ga4_id": "ignored"},
            consent_data={"gcl_id": "gcl-1", "ga4_id": "ga4-1", "accepted": "true"},
        )

        result = SessionService(Mock(), Mock(), Mock()).get_analytics(session)

        assert result.session_id == session.session_id
        assert result.gcl_id == "gcl-1"
        assert result.ga4_id == "ga4-1"
        assert result.to_crm_payload() == {
            "gcl_id": "gcl-1",
            "ga4_id": "ga4-1",
            "utm_source": None,
            "utm_medium": None,
            "utm_campaign": None,
            "utm_content": None,
        }

    def test_get_analytics_reads_utm_params_from_consent(self) -> None:
        session = build_test_session_response(
            consent_data={
                "utm_source": "google",
                "utm_medium": "cpc",
                "utm_campaign": "spring_launch",
                "utm_content": "hero",
            },
        )

        result = SessionService(Mock(), Mock(), Mock()).get_analytics(session)

        assert result.to_crm_payload() == {
            "gcl_id": None,
            "ga4_id": None,
            "utm_source": "google",
            "utm_medium": "cpc",
            "utm_campaign": "spring_launch",
            "utm_content": "hero",
        }

    def test_get_analytics_missing_ids_returns_nulls(self) -> None:
        session = build_test_session_response(consent_data=None)

        result = SessionService(Mock(), Mock(), Mock()).get_analytics(session)

        assert result.gcl_id is None
        assert result.ga4_id is None
        assert result.utm_source is None
        assert result.utm_medium is None
        assert result.utm_campaign is None
        assert result.utm_content is None

    @patch("app.services.sessions.SessionSerialiser")
    def test_update_session_delegates_to_serialiser(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.update_existing_record.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        result = service.update_session(session_id, status=SessionStatus.IN_PROGRESS.value)

        assert isinstance(result, SessionResponse)
        mock_serialiser.update_existing_record.assert_called_once()

    @patch("app.services.sessions.SessionSerialiser")
    def test_get_session_offer_from_decision_offer_id(
        self, mock_serialiser_class: Mock, session_id: UUID, session_model: SessionModel
    ):
        offer_id = str(uuid4())
        session_model.offer = {"offer_id": offer_id}  # type: ignore
        session_model.status = SessionStatus.COMPLETED.value  # type: ignore
        mock_serialiser = Mock()
        mock_serialiser_class.return_value = mock_serialiser
        mock_serialiser.get_existing_data.return_value = session_model

        service = SessionService(Mock(), Mock(), Mock())
        result = service.get_session_offer(session_id)

        assert result.offer_id == offer_id
        assert result.session_id == session_id
        assert result.status == SessionStatus.COMPLETED.value

    @patch("app.services.sessions.app_secrets")
    @patch("app.services.merchant_session.MerchantSessionService")
    def test_evaluate_session_missing_opportunity_schedules_crm_then_databricks(
        self, mock_merchant_cls: Mock, mock_secrets: Mock, session_id: UUID
    ) -> None:
        mock_secrets.environment = "test"
        mock_secrets.databricks_job_id = "job"
        mock_secrets.databricks_job_run_endpoint = "/run"
        session = Mock()
        session.opportunity_id = None
        session.review = None
        mock_lambda = Mock()
        service = SessionService(Mock(), mock_lambda, Mock())
        mock_merchant_cls.return_value.resolve_opportunity.return_value = session

        with patch.object(service, "get_session", return_value=session):
            result = service.evaluate_session(session_id)

        assert result is session
        mock_merchant_cls.assert_called_once_with(service, mock_lambda)
        mock_merchant_cls.return_value.resolve_opportunity.assert_called_once_with(session)
        mock_lambda.invoke_lambda_function_async.assert_called_once()

    @patch("app.services.sessions.app_secrets")
    def test_evaluate_session_with_opportunity_invokes_databricks(self, mock_secrets: Mock, session_id: UUID) -> None:
        mock_secrets.environment = "test"
        mock_secrets.databricks_job_id = "job"
        mock_secrets.databricks_job_run_endpoint = "/run"
        session = Mock()
        session.opportunity_id = "006ABC"
        session.review = None
        mock_lambda = Mock()
        service = SessionService(Mock(), mock_lambda, Mock())

        with patch.object(service, "get_session", return_value=session):
            result = service.evaluate_session(session_id)

        assert result is session
        mock_lambda.invoke_lambda_function_async.assert_called_once()

    @patch("app.services.sessions.app_secrets")
    def test_evaluate_session_with_request_merges_review_and_invokes_databricks(
        self, mock_secrets: Mock, session_id: UUID
    ) -> None:
        mock_secrets.environment = "test"
        mock_secrets.databricks_job_id = "job"
        mock_secrets.databricks_job_run_endpoint = "/run"
        session = Mock()
        session.opportunity_id = "006ABC"
        session.review = {"existing": "value"}
        updated = Mock()
        updated.opportunity_id = "006ABC"
        mock_lambda = Mock()
        service = SessionService(Mock(), mock_lambda, Mock())
        request = EvaluateSessionRequest(review={"new_key": "new_value"})

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(service, "update_session", return_value=updated) as mock_update,
        ):
            result = service.evaluate_session(session_id, request)

        assert result is updated
        mock_update.assert_called_once_with(
            session_id,
            review={"existing": "value", "review": {"new_key": "new_value"}},
            status=SessionStatus.REVIEWED.value,
        )
        mock_lambda.invoke_lambda_function_async.assert_called_once()

    @patch("app.services.sessions.app_secrets")
    def test_evaluate_session_empty_request_does_not_mark_reviewed(self, mock_secrets: Mock, session_id: UUID) -> None:
        mock_secrets.environment = "test"
        mock_secrets.databricks_job_id = "job"
        mock_secrets.databricks_job_run_endpoint = "/run"
        session = Mock()
        session.opportunity_id = "006ABC"
        mock_lambda = Mock()
        service = SessionService(Mock(), mock_lambda, Mock())
        request = EvaluateSessionRequest()

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(service, "update_session") as mock_update,
        ):
            result = service.evaluate_session(session_id, request)

        assert result is session
        mock_update.assert_not_called()
        mock_lambda.invoke_lambda_function_async.assert_called_once()

    @patch("app.services.sessions.app_secrets")
    def test_invoke_send_otp_queues_async_handler(self, mock_secrets: Mock, session_id: UUID) -> None:
        mock_secrets.environment = "test"
        session = Mock()
        session.session_id = session_id
        session.application_id = "Test Application"
        mock_lambda = Mock()
        service = SessionService(Mock(), mock_lambda, Mock())

        with patch.object(service, "record_otp_send", return_value=session):
            service.invoke_send_otp(session)

        mock_lambda.invoke_lambda_function_async.assert_called_once_with(
            function_name="faas-s2o-orchestrator-test",
            payload={
                "event_type": "async",
                "async_function": "app.api.events.otp.handle_otp_event",
                "params": {
                    "session_id": str(session_id),
                    "application_id": "Test Application",
                    "channel": OTPChannel.SMS.value,
                },
            },
        )

    @patch("app.services.sessions.app_secrets")
    def test_invoke_send_otp_passes_whatsapp_channel(self, mock_secrets: Mock, session_id: UUID) -> None:
        mock_secrets.environment = "test"
        session = Mock()
        session.session_id = session_id
        session.application_id = "Test Application"
        mock_lambda = Mock()
        service = SessionService(Mock(), mock_lambda, Mock())

        with patch.object(service, "record_otp_send", return_value=session):
            service.invoke_send_otp(session, OTPChannel.WHATSAPP)

        payload = mock_lambda.invoke_lambda_function_async.call_args.kwargs["payload"]
        assert payload["params"]["channel"] == OTPChannel.WHATSAPP.value
