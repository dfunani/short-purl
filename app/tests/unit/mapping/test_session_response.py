"""Unit tests for SessionResponse helpers."""

from datetime import datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.mapping.models.responses.sessions import SessionResponse
from app.mapping.types import SessionStatus, SessionType


@pytest.mark.unit
class TestSessionResponseExtractHelpers:
    def test_extract_bureau_id_returns_ids(self) -> None:
        individual_id = uuid4()
        company_id = uuid4()

        result = SessionResponse._extract_bureau_id(
            {
                "individual": {"id": individual_id},
                "company": {"id": company_id},
                "skipped": {},
            }
        )

        assert result == {
            "individual": individual_id,
            "company": company_id,
        }

    def test_extract_bureau_id_none_when_empty(self) -> None:
        assert SessionResponse._extract_bureau_id(None) is None
        assert SessionResponse._extract_bureau_id({}) is None

    def test_extract_otp_verified_true_when_verified_at_fresh(self) -> None:
        assert SessionResponse._extract_otp_verified({"verified_at": datetime.now().isoformat()}) is True

    def test_extract_otp_verified_false_when_verified_at_expired(self) -> None:
        assert SessionResponse._extract_otp_verified({"verified_at": "2026-01-01T00:00:00"}) is False

    def test_extract_otp_verified_false_when_missing(self) -> None:
        assert SessionResponse._extract_otp_verified(None) is False
        assert SessionResponse._extract_otp_verified({}) is False
        assert SessionResponse._extract_otp_verified({"sent_at": "2026-01-01T00:00:00"}) is False

    def test_extract_otp_verified_false_when_verified_at_empty(self) -> None:
        assert SessionResponse._extract_otp_verified({"verified_at": None}) is False
        assert SessionResponse._extract_otp_verified({"verified_at": ""}) is False

    def test_validate_model_from_session_uses_extract_helpers(self) -> None:
        bureau_id = uuid4()
        verified_at = datetime.now().isoformat()
        session = MagicMock()
        session.id = uuid4()
        session.partner_id = uuid4()
        session.merchant_id = "RC-026815"
        session.application_id = "+27821234567"
        session.session_type = SessionType.FAAS.value
        session.status = SessionStatus.IN_PROGRESS.value
        session.uploads = 0
        session.responses = 0
        session.data = {"uploads": [], "responses": []}
        session.decision = None
        session.merchant = None
        session.pre_existing_records = None
        session.offer = None
        session.bureau = {"individual": {"id": bureau_id}}
        session.otp = {"verified_at": verified_at}
        session.otp_channel = "whatsapp"
        session.consent = {"accepted": "true"}
        session.opportunity_id = None
        session.review = None
        session.communications = None
        session.cases = None
        session.created_at = datetime.now()
        session.updated_at = datetime.now()

        response = SessionResponse.validate_model_from_session(session)

        assert response.bureau == {"individual": bureau_id}
        assert response.otp is True
        assert response.otp_channel == "whatsapp"
        assert response.consent is True
