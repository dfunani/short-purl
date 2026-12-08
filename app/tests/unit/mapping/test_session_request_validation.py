"""Unit tests for session request validation."""

from uuid import uuid4

import pytest

from app.mapping.models.requests.sessions import (
    CreateSessionRequest,
    UpdateSessionMerchantRequest,
    VerifyOTPRequest,
)
from app.mapping.types import BureauEntityType, EntityType, OTPChannel, SessionType
from app.utils.exceptions import (
    OTPVerificationError,
    SessionCreationError,
    SessionUpdateError,
)

TEST_ENTITY_NAME = "Test Merchant"
TEST_INDUSTRY = "Shoes / Footwear"
TEST_CONSENT = {"accepted": "true"}


@pytest.mark.unit
class TestCreateSessionRequestValidation:
    def test_salesforce_missing_merchant_id_raises(self) -> None:
        with pytest.raises(SessionCreationError, match="Merchant ID is required"):
            CreateSessionRequest(
                partner_id=uuid4(),
                application_id="app-1",
                opportunity_id="006TESTOPPORTUNITY",
                session_type=SessionType.SALESFORCE,
            )

    def test_salesforce_missing_opportunity_id_is_allowed(self) -> None:
        request = CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id="RC-1234567",
            application_id="app-1",
            session_type=SessionType.SALESFORCE,
        )

        assert request.opportunity_id is None
        assert request.merchant_id == "RC-1234567"

    def test_missing_consent_raises(self) -> None:
        with pytest.raises(SessionCreationError, match="Consent is required"):
            CreateSessionRequest(
                partner_id=uuid4(),
                application_id="+27821234567",
                session_type=SessionType.FAAS,
            )

    def test_unknown_session_type_passes_through(self) -> None:
        request = CreateSessionRequest.model_construct(
            partner_id=uuid4(),
            application_id="app-1",
            session_type="unknown",
            merchant_id=None,
            opportunity_id=None,
            consent=None,
        )

        result = request.validate_session_type()

        assert result is request


@pytest.mark.unit
class TestCreateSessionRequestOTPChannel:
    def test_otp_channel_is_optional(self) -> None:
        request = CreateSessionRequest(
            partner_id=uuid4(),
            application_id="+27821234567",
            session_type=SessionType.FAAS,
            consent=TEST_CONSENT,
        )
        assert request.otp_channel is None

    def test_otp_channel_accepts_whatsapp(self) -> None:
        request = CreateSessionRequest(
            partner_id=uuid4(),
            application_id="+27821234567",
            session_type=SessionType.FAAS,
            otp_channel=OTPChannel.WHATSAPP,
            consent=TEST_CONSENT,
        )
        assert request.otp_channel == OTPChannel.WHATSAPP

    def test_invalid_otp_channel_raises(self) -> None:
        with pytest.raises(ValueError):
            CreateSessionRequest(
                partner_id=uuid4(),
                application_id="+27821234567",
                session_type=SessionType.FAAS,
                otp_channel="email",  # type: ignore[arg-type]
                consent=TEST_CONSENT,
            )


@pytest.mark.unit
class TestOTPChannelFromValue:
    def test_valid_sms(self) -> None:
        assert OTPChannel.from_value("sms") == OTPChannel.SMS

    def test_valid_whatsapp(self) -> None:
        assert OTPChannel.from_value("whatsapp") == OTPChannel.WHATSAPP

    def test_none_defaults_to_sms(self) -> None:
        assert OTPChannel.from_value(None) == OTPChannel.SMS

    def test_invalid_defaults_to_sms(self) -> None:
        assert OTPChannel.from_value("email") == OTPChannel.SMS

    def test_invalid_uses_provided_default(self) -> None:
        assert (
            OTPChannel.from_value(None, default=OTPChannel.WHATSAPP)
            == OTPChannel.WHATSAPP
        )

    def test_enum_value_round_trips(self) -> None:
        assert OTPChannel.from_value(OTPChannel.WHATSAPP) == OTPChannel.WHATSAPP


@pytest.mark.unit
class TestOTPSendRequest:
    def test_dumps_channel_as_string(self) -> None:
        from app.mapping.models.otp import OTPSendRequest

        payload = OTPSendRequest(
            session_id=str(uuid4()),
            to="+27821234567",
            channel=OTPChannel.WHATSAPP,
        ).model_dump(mode="json")

        assert payload["channel"] == "whatsapp"
        assert isinstance(payload["channel"], str)


@pytest.mark.unit
class TestOTPEventParams:
    def test_defaults_channel_to_sms(self) -> None:
        from app.mapping.models.otp import OTPEventParams

        params = OTPEventParams(session_id=uuid4(), application_id="+27821234567")
        assert params.channel == OTPChannel.SMS

    def test_null_channel_defaults_to_sms(self) -> None:
        from app.mapping.models.otp import OTPEventParams

        params = OTPEventParams.model_validate(
            {
                "session_id": str(uuid4()),
                "application_id": "+27821234567",
                "channel": None,
            }
        )
        assert params.channel == OTPChannel.SMS

    def test_parses_whatsapp(self) -> None:
        from app.mapping.models.otp import OTPEventParams

        params = OTPEventParams.model_validate(
            {
                "session_id": str(uuid4()),
                "application_id": "+27821234567",
                "channel": "whatsapp",
            }
        )
        assert params.channel == OTPChannel.WHATSAPP


@pytest.mark.unit
class TestVerifyOTPRequest:
    def test_valid_otp(self) -> None:
        request = VerifyOTPRequest(otp="123456")
        assert request.otp == "123456"

    def test_invalid_otp_raises(self) -> None:
        with pytest.raises(OTPVerificationError, match="6-digit"):
            VerifyOTPRequest(otp="12345")


@pytest.mark.unit
class TestUpdateSessionMerchantRequest:
    def test_valid_company_registration(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            company_registration_number="2020/123456/07",
            entity_type=EntityType.PTY_LIMITED,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )
        assert request.id_number == "9001015800088"
        assert request.company_registration_number == "2020/123456/07"
        assert request.entity_name == TEST_ENTITY_NAME

    def test_valid_individual_id(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            entity_type=EntityType.SOLE_PROPRIETORSHIP,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )
        assert request.id_number == "9001015800088"
        assert request.entity_name == TEST_ENTITY_NAME

    def test_invalid_company_registration_raises(self) -> None:
        with pytest.raises(
            SessionUpdateError, match="Invalid RSA company registration"
        ):
            UpdateSessionMerchantRequest(
                id_number="9001015800088",
                company_registration_number="not-a-company-id",
                entity_type=EntityType.PTY_LIMITED,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_invalid_individual_id_raises(self) -> None:
        with pytest.raises(SessionUpdateError, match="13-digit RSA ID"):
            UpdateSessionMerchantRequest(
                id_number="123",
                entity_type=EntityType.SOLE_PROPRIETORSHIP,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_invalid_individual_month_raises(self) -> None:
        with pytest.raises(SessionUpdateError, match="invalid date of birth"):
            UpdateSessionMerchantRequest(
                id_number="9013015800085",
                entity_type=EntityType.SOLE_PROPRIETORSHIP,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_invalid_individual_day_raises(self) -> None:
        with pytest.raises(SessionUpdateError, match="invalid date of birth"):
            UpdateSessionMerchantRequest(
                id_number="9002325800085",
                entity_type=EntityType.SOLE_PROPRIETORSHIP,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_invalid_individual_citizenship_raises(self) -> None:
        with pytest.raises(SessionUpdateError, match="citizenship indicator"):
            UpdateSessionMerchantRequest(
                id_number="9001015800285",
                entity_type=EntityType.SOLE_PROPRIETORSHIP,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_invalid_individual_checksum_raises(self) -> None:
        with pytest.raises(SessionUpdateError, match="invalid checksum"):
            UpdateSessionMerchantRequest(
                id_number="9001015800080",
                entity_type=EntityType.SOLE_PROPRIETORSHIP,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_valid_company_registration_k_format(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            company_registration_number="k2020123456",
            entity_type=EntityType.PTY_LIMITED,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )
        assert request.company_registration_number == "K2020123456"

    def test_valid_company_registration_ck_format(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            company_registration_number="ck1234567890",
            entity_type=EntityType.PTY_LIMITED,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )
        assert request.company_registration_number == "CK1234567890"

    def test_company_registration_too_long_raises(self) -> None:
        with pytest.raises(SessionUpdateError, match="less than 255 characters"):
            UpdateSessionMerchantRequest(
                id_number="9001015800088",
                company_registration_number="X" * 256,
                entity_type=EntityType.PTY_LIMITED,
                entity_name=TEST_ENTITY_NAME,
                industry=TEST_INDUSTRY,
            )

    def test_bureau_entity_type_individual_without_company_registration(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            entity_type=EntityType.SOLE_PROPRIETORSHIP,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )

        assert request.bureau_entity_type == BureauEntityType.INDIVIDUAL

    def test_bureau_entity_type_company_when_registration_present(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            company_registration_number="2020/123456/07",
            entity_type=EntityType.PTY_LIMITED,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )

        assert request.bureau_entity_type == BureauEntityType.COMPANY

    def test_model_dump_includes_bureau_entity_type(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            company_registration_number="2020/123456/07",
            entity_type=EntityType.PTY_LIMITED,
            entity_name=TEST_ENTITY_NAME,
            industry=TEST_INDUSTRY,
        )

        payload = request.model_dump(mode="json")

        assert payload["entity_name"] == TEST_ENTITY_NAME
        assert payload["bureau_entity_type"] == BureauEntityType.COMPANY.value
        assert payload["industry_group"] is None
        assert payload["industry"] == TEST_INDUSTRY

    def test_industry_fields_optional_when_omitted(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            entity_type=EntityType.SOLE_PROPRIETORSHIP,
            entity_name=TEST_ENTITY_NAME,
        )

        payload = request.model_dump(mode="json")

        assert payload["industry_group"] is None
        assert payload["industry"] is None

    def test_model_dump_includes_industry_fields(self) -> None:
        request = UpdateSessionMerchantRequest(
            id_number="9001015800088",
            company_registration_number="2020/123456/07",
            entity_type=EntityType.PTY_LIMITED,
            entity_name=TEST_ENTITY_NAME,
            industry_group="Clothing / Textiles / Footwear",
            industry=TEST_INDUSTRY,
        )

        payload = request.model_dump(mode="json")

        assert payload["industry_group"] == "Clothing / Textiles / Footwear"
        assert payload["industry"] == "Shoes / Footwear"
