"""Unit tests for WhatsappMessagingClient → outbound messenger."""

from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integration.messaging.whatsapp import WhatsappMessagingClient
from app.mapping.models.messages import MessageResponse
from app.mapping.types import MessageChannel, MessageTemplate
from app.utils.exceptions import DependencyError


def _message(
    *,
    template: MessageTemplate = MessageTemplate.OFFER_APPROVED,
    context: dict[str, Any] | None = None,
) -> MessageResponse:
    return MessageResponse(
        id=uuid4(),
        session_id=uuid4(),
        channel=MessageChannel.WHATSAPP,
        recipient="+27821234567",
        template=template,
        event_key="decision-1",
        context=({"link": "https://offer.example/abc", "amount": "1000"} if context is None else context),
        attempts=0,
        max_attempts=3,
    )


@pytest.mark.unit
class TestWhatsappMessagingClient:
    @pytest.fixture(autouse=True)
    def _secrets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.integration.messaging.whatsapp.app_secrets.messenger_api_url",
            "http://messenger:8000/messenger",
        )
        monkeypatch.setattr(
            "app.integration.messaging.whatsapp.app_secrets.communication_templates",
            {
                MessageTemplate.OFFER_APPROVED: "HX_APPROVED",
                MessageTemplate.OFFER_DECLINED: "HX_DECLINED",
                MessageTemplate.PENDING_REVIEW: "HX_REVIEW",
                MessageTemplate.SESSION_FAILED: "HX_REVIEW",
                MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING: "HX_UNDERWRITING",
                MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA: "HX_FINANCIAL_DATA",
            },
        )
        monkeypatch.setattr("app.integration.messaging.whatsapp.app_secrets.token", "test-token")

    @patch("app.integration.messaging.whatsapp.requests.post")
    def test_offer_approved_sends_content_sid_and_context(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True, json=lambda: {"provider_message_sid": "SM1"})
        WhatsappMessagingClient().send(_message())

        mock_post.assert_called_once()
        kwargs = mock_post.call_args.kwargs
        assert kwargs["json"]["content_sid"] == "HX_APPROVED"
        assert kwargs["json"]["content_variables"] == {
            "link": "https://offer.example/abc",
            "amount": "1000",
        }
        assert kwargs["json"]["recipient"] == "+27821234567"
        assert kwargs["headers"]["Authorization"] == "Bearer test-token"
        assert mock_post.call_args.args[0].endswith("/api/v1/messages/send")

    @patch("app.integration.messaging.whatsapp.requests.post")
    def test_pending_review_sends_full_context(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True, json=lambda: {"provider_message_sid": "SM2"})
        context = {"session_id": "s1", "message": "Application under review"}
        WhatsappMessagingClient().send(_message(template=MessageTemplate.PENDING_REVIEW, context=context))

        payload = mock_post.call_args.kwargs["json"]
        assert payload["content_sid"] == "HX_REVIEW"
        assert payload["content_variables"] == context

    def test_missing_messenger_url_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("app.integration.messaging.whatsapp.app_secrets.messenger_api_url", None)
        with pytest.raises(DependencyError, match="messenger_api_url"):
            WhatsappMessagingClient().send(_message())

    @patch("app.integration.messaging.whatsapp.requests.post")
    def test_missing_template_sid_falls_back_to_body(
        self, mock_post: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.integration.messaging.whatsapp.app_secrets.communication_templates",
            {},
        )
        mock_post.return_value = MagicMock(ok=True, json=lambda: {"provider_message_sid": "SM3"})
        WhatsappMessagingClient().send(_message())

        payload = mock_post.call_args.kwargs["json"]
        assert "content_sid" not in payload
        assert "Your funding approval is ready. Amount: 1000" in payload["body"]
        assert "Access your approved funding now." in payload["body"]

    @patch("app.integration.messaging.whatsapp.requests.post")
    def test_subject_to_templates_send_full_context(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True, json=lambda: {"provider_message_sid": "SM4"})
        cases = (
            (MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA, "HX_FINANCIAL_DATA"),
            (MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING, "HX_UNDERWRITING"),
        )
        for template, content_sid in cases:
            mock_post.reset_mock()
            context = {
                "session_id": "s1",
                "offer_category": template.value,
                "message": "Offer communication resolved",
                "missing_statement_months": "last 6 months",
            }
            WhatsappMessagingClient().send(_message(template=template, context=context))
            payload = mock_post.call_args.kwargs["json"]
            assert payload["content_sid"] == content_sid
            assert payload["content_variables"] == context

    @patch("app.integration.messaging.whatsapp.requests.post")
    def test_missing_template_sid_subject_to_falls_back_to_body(
        self, mock_post: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.integration.messaging.whatsapp.app_secrets.communication_templates",
            {},
        )
        mock_post.return_value = MagicMock(ok=True, json=lambda: {"provider_message_sid": "SM5"})
        WhatsappMessagingClient().send(_message(template=MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA, context={}))

        body = mock_post.call_args.kwargs["json"]["body"]
        assert "indicative funding which is subject to final checks." in body

    def test_unknown_template_raises(self) -> None:
        with pytest.raises(ValidationError, match="1 validation error for MessageResponse"):
            WhatsappMessagingClient().send(_message(template="unknown_template", context={}))  # type: ignore[arg-type]

    @patch("app.integration.messaging.whatsapp.requests.post")
    def test_http_error_raises_dependency_error(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=False, status_code=502, text="bad gateway")
        with pytest.raises(DependencyError, match="WhatsApp send failed"):
            WhatsappMessagingClient().send(_message(template=MessageTemplate.OFFER_DECLINED, context={}))
