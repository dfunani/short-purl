"""Unit tests for WhatsappTemplatesFactory."""

import pytest

from app.factories.templates.whatsapp import WhatsappTemplatesFactory
from app.mapping.types import MessageTemplate


@pytest.mark.unit
class TestWhatsappTemplatesFactory:
    @pytest.fixture
    def factory(self) -> WhatsappTemplatesFactory:
        return WhatsappTemplatesFactory()

    def test_create_offer_approved(self, factory: WhatsappTemplatesFactory) -> None:
        body = factory.create(MessageTemplate.OFFER_APPROVED, {"amount": "25000"})
        assert "Your funding approval is ready. Amount: 25000" in body
        assert "One fixed fee, no collateral" in body
        assert "Access your approved funding now." in body
        assert "GoTyme Bank | FSP 49140 | NCRCP 10774" in body

    def test_create_offer_approved_requires_amount(self, factory: WhatsappTemplatesFactory) -> None:
        with pytest.raises(ValueError, match="amount is required for offer approved"):
            factory.create(MessageTemplate.OFFER_APPROVED, {})

    def test_create_offer_declined(self, factory: WhatsappTemplatesFactory) -> None:
        body = factory.create(MessageTemplate.OFFER_DECLINED, {})
        assert "Thank you for applying for funding with GoTyme for Business." in body
        assert "we can't approve funding at this time." in body
        assert "[support link]" in body
        assert "offer link" not in body.lower()

    def test_create_pending_review(self, factory: WhatsappTemplatesFactory) -> None:
        body = factory.create(MessageTemplate.PENDING_REVIEW, {})
        assert "We're still reviewing your application." in body
        assert "No further action is required from you at this stage." in body

    def test_create_subject_to_financial_data(self, factory: WhatsappTemplatesFactory) -> None:
        body = factory.create(MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA, {})
        assert "indicative funding which is subject to final checks." in body
        assert "One fixed fee, no collateral" in body
        assert "GoTyme Bank | FSP 49140 | NCRCP 10774" in body

    def test_create_subject_to_underwriting(self, factory: WhatsappTemplatesFactory) -> None:
        body = factory.create(MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING, {})
        assert "data provided is not sufficient" in body
        assert "latest 6 months" in body

    def test_create_unsupported_template_raises(self, factory: WhatsappTemplatesFactory) -> None:
        with pytest.raises(ValueError, match="Unsupported template"):
            factory.create(MessageTemplate.SESSION_FAILED, {})

    def test_direct_template_helpers(self, factory: WhatsappTemplatesFactory) -> None:
        assert "Amount: 1000" in factory.create_offer_approved({"amount": 1000})
        assert "can't approve funding" in factory.create_offer_declined({})
        assert "still reviewing" in factory.create_pending_review({})
        assert "indicative funding" in factory.create_offer_subject_to_financial_data({})
        assert "latest 6 months" in factory.create_offer_subject_to_underwriting({})

    def test_create_keeps_amount_when_extra_context_present(self, factory: WhatsappTemplatesFactory) -> None:
        body = factory.create(
            MessageTemplate.OFFER_APPROVED,
            {"amount": "R1000", "session_id": "s1", "message": "internal"},
        )
        assert "Amount: R1000" in body
