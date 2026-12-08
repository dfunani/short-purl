"""Unit tests for SessionSerialiser.

The serialiser is constructed with an injected SQLAlchemy ``Session``
(``SessionSerialiser(db)``) and uses it directly for all queries. These tests
pass a ``MagicMock`` session so query/commit/refresh behaviour can be asserted
without a real database. Session lifecycle (open/close/rollback) is owned by the
caller (``get_db`` for HTTP, ``with SessionLocal()`` for Lambda events), not the
serialiser.
"""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.database.models.sessions import Session as SessionModel
from app.database.serialisers.sessions import SessionSerialiser
from app.mapping.models.requests.sessions import CreateSessionRequest
from app.mapping.models.sessions import UpdateSessionData
from app.mapping.types import OTPChannel, SessionType
from app.utils.exceptions import SessionNotFoundError


@pytest.mark.unit
class TestSessionSerialiser:
    """Test class for SessionSerialiser"""

    @pytest.fixture
    def mock_db(self) -> MagicMock:
        """A mock SQLAlchemy session injected into the serialiser."""
        return MagicMock()

    @pytest.fixture
    def session_payload(self) -> CreateSessionRequest:
        """Create sample CreateSessionRequest"""
        return CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id="Test Merchant",
            application_id="+27821234567",
            session_type=SessionType.FAAS,
            consent={
                "terms_and_conditions": "accepted",
                "privacy_policy": "accepted",
                "marketing_communications": "accepted",
            },
        )

    @pytest.fixture
    def session_model(self, session_payload: CreateSessionRequest) -> SessionModel:
        """Create sample Session model"""
        session = SessionModel()
        session.id = uuid4()  # type: ignore
        session.partner_id = session_payload.partner_id  # type: ignore
        session.merchant_id = session_payload.merchant_id  # type: ignore
        session.application_id = session_payload.application_id  # type: ignore
        session.session_type = session_payload.session_type.value  # type: ignore
        session.otp_channel = (session_payload.otp_channel or OTPChannel.SMS).value  # type: ignore
        return session

    def test_get_existing_data_success(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """Test successful data retrieval"""
        mock_db.execute.return_value.scalars.return_value.first.return_value = session_model

        result = SessionSerialiser(mock_db).get_existing_data(session_model.id)  # type: ignore

        assert result == session_model
        mock_db.execute.assert_called_once()
        query = mock_db.execute.call_args.args[0]
        assert query._for_update_arg is None

    def test_get_existing_data_with_lock(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """When lock=True the select uses FOR UPDATE."""
        mock_db.execute.return_value.scalars.return_value.first.return_value = session_model

        result = SessionSerialiser(mock_db).get_existing_data(session_model.id, lock=True)  # type: ignore

        assert result == session_model
        mock_db.execute.assert_called_once()
        query = mock_db.execute.call_args.args[0]
        assert query._for_update_arg is not None

    def test_get_existing_data_not_found(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """Test data retrieval when record not found"""
        mock_db.execute.return_value.scalars.return_value.first.return_value = None

        result = SessionSerialiser(mock_db).get_existing_data(session_model.id)  # type: ignore

        assert result is None
        mock_db.execute.assert_called_once()

    def test_insert_new_record_success(
        self,
        mock_db: MagicMock,
        session_payload: CreateSessionRequest,
    ) -> None:
        """Test successful record insertion"""
        # No existing session found, so a new one is created.
        mock_db.execute.return_value.scalar_one_or_none.return_value = None

        def set_id(session_obj: SessionModel) -> None:
            if getattr(session_obj, "id", None) is None:
                session_obj.id = uuid4()  # type: ignore

        mock_db.refresh.side_effect = set_id

        result = SessionSerialiser(mock_db).insert_new_record(session_payload)

        assert isinstance(result, SessionModel)
        assert bool(result.partner_id == session_payload.partner_id)
        assert bool(result.merchant_id == session_payload.merchant_id)
        assert bool(result.application_id == session_payload.application_id)
        assert bool(result.session_type == session_payload.session_type.value)
        assert result.otp_channel == OTPChannel.SMS.value
        assert result.otp is None
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
        mock_db.refresh.assert_called_once()

    def test_insert_new_record_salesforce_omitted_channel_is_null(
        self,
        mock_db: MagicMock,
    ) -> None:
        payload = CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id="Test Merchant",
            application_id="Test Application",
            opportunity_id="006TESTOPPORTUNITY",
            session_type=SessionType.SALESFORCE,
        )
        mock_db.execute.return_value.scalar_one_or_none.return_value = None

        def set_id(session_obj: SessionModel) -> None:
            if getattr(session_obj, "id", None) is None:
                session_obj.id = uuid4()  # type: ignore

        mock_db.refresh.side_effect = set_id

        result = SessionSerialiser(mock_db).insert_new_record(payload)

        assert result.otp_channel is None

    def test_insert_new_record_persists_whatsapp_otp_channel(
        self,
        mock_db: MagicMock,
        session_payload: CreateSessionRequest,
    ) -> None:
        session_payload.otp_channel = OTPChannel.WHATSAPP
        mock_db.execute.return_value.scalar_one_or_none.return_value = None

        def set_id(session_obj: SessionModel) -> None:
            if getattr(session_obj, "id", None) is None:
                session_obj.id = uuid4()  # type: ignore

        mock_db.refresh.side_effect = set_id

        result = SessionSerialiser(mock_db).insert_new_record(session_payload)

        assert result.otp_channel == OTPChannel.WHATSAPP.value

    def test_insert_new_record_returns_existing(
        self,
        mock_db: MagicMock,
        session_payload: CreateSessionRequest,
        session_model: SessionModel,
    ) -> None:
        """When a matching session already exists it is returned as-is."""
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        result = SessionSerialiser(mock_db).insert_new_record(session_payload)

        assert result == session_model
        assert result.otp_channel == OTPChannel.SMS.value
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_called()

    def test_insert_new_record_updates_otp_channel_on_existing(
        self,
        mock_db: MagicMock,
        session_payload: CreateSessionRequest,
        session_model: SessionModel,
    ) -> None:
        session_model.otp_channel = OTPChannel.SMS.value  # type: ignore
        session_payload.otp_channel = OTPChannel.WHATSAPP
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        result = SessionSerialiser(mock_db).insert_new_record(session_payload)

        assert result == session_model
        mock_db.add.assert_not_called()
        mock_db.commit.assert_called_once()
        mock_db.refresh.assert_called_once_with(session_model)

    def test_insert_new_record_omitted_channel_does_not_overwrite_existing(
        self,
        mock_db: MagicMock,
        session_payload: CreateSessionRequest,
        session_model: SessionModel,
    ) -> None:
        session_model.otp_channel = OTPChannel.WHATSAPP.value  # type: ignore
        session_payload.otp_channel = None
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        result = SessionSerialiser(mock_db).insert_new_record(session_payload)

        assert result == session_model
        assert result.otp_channel == OTPChannel.WHATSAPP.value
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_called()

    def test_insert_new_record_same_otp_channel_returns_existing(
        self,
        mock_db: MagicMock,
        session_payload: CreateSessionRequest,
        session_model: SessionModel,
    ) -> None:
        session_model.otp_channel = OTPChannel.SMS.value  # type: ignore
        session_payload.otp_channel = OTPChannel.SMS
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        result = SessionSerialiser(mock_db).insert_new_record(session_payload)

        assert result == session_model
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_called()

    def test_insert_new_record_filters_by_opportunity_id(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """When opportunity_id is set the dedup query filters on it."""
        from app.mapping.types import SessionType

        payload = CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id="Test Merchant",
            application_id="Test Application",
            opportunity_id="006TESTOPPORTUNITY",
            session_type=SessionType.SALESFORCE,
        )
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        result = SessionSerialiser(mock_db).insert_new_record(payload)

        assert result == session_model
        dedup_query = mock_db.execute.call_args_list[1].args[0]
        compiled = str(dedup_query.compile(compile_kwargs={"literal_binds": True}))
        assert "opportunity_id" in compiled
        assert "006TESTOPPORTUNITY" in compiled

    def test_update_existing_record_success(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """Test successful record update"""
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        update_request = UpdateSessionData(status="updated", uploads=1, responses=1)

        result = SessionSerialiser(mock_db).update_existing_record(session_model.id, update_request)  # type: ignore

        assert result == session_model
        mock_db.commit.assert_called_once()
        mock_db.refresh.assert_called_once()

    def test_update_existing_record_not_found(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """Test record update when record not found"""
        mock_db.execute.return_value.scalar_one_or_none.return_value = None

        update_request = UpdateSessionData(status="updated")

        with pytest.raises(SessionNotFoundError) as exc_info:
            SessionSerialiser(mock_db).update_existing_record(session_model.id, update_request)  # type: ignore
        assert "not found" in str(exc_info.value).lower()

    def test_delete_existing_record_success(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """Test successful record deletion"""
        mock_db.execute.return_value.scalar_one_or_none.return_value = session_model

        result = SessionSerialiser(mock_db).delete_existing_record(session_model.id)  # type: ignore

        assert result == session_model
        mock_db.delete.assert_called_once_with(session_model)
        mock_db.commit.assert_called_once()

    def test_delete_existing_record_not_found(
        self,
        mock_db: MagicMock,
        session_model: SessionModel,
    ) -> None:
        """Test record deletion when record not found"""
        mock_db.execute.return_value.scalar_one_or_none.return_value = None

        with pytest.raises(SessionNotFoundError) as exc_info:
            SessionSerialiser(mock_db).delete_existing_record(session_model.id)  # type: ignore
        assert "not found" in str(exc_info.value).lower()
