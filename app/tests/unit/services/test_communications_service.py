"""Unit tests for CommunicationsService.

Enqueue is fire-and-forget: every failure is logged and swallowed so a journey
write can never be rolled back by the communications queue.
"""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.mapping.types import MessageChannel, MessageTemplate, SessionType
from app.services.communications import CommunicationsService
from app.tests.conftest import (
    TEST_CELLPHONE,
    build_test_session_response,
    build_v1_salesforce_session_response,
)
from app.utils.exceptions import OrchestratorServiceError


def _service() -> tuple[CommunicationsService, MagicMock]:
    lambda_service = MagicMock()
    return CommunicationsService(lambda_service), lambda_service


@pytest.mark.unit
class TestEnqueue:
    def test_v2_session_uses_application_id(self) -> None:
        service, lambda_service = _service()
        session = build_test_session_response(session_type=SessionType.FAAS.value)

        service.enqueue(
            session,
            MessageTemplate.OFFER_APPROVED,
            event_key=MessageTemplate.OFFER_APPROVED.value,
        )

        payload = lambda_service.invoke_lambda_function_async.call_args.kwargs[
            "payload"
        ]
        assert payload["event_type"] == "async"
        assert payload["async_function"] == "app.api.events.messages.handle_new_message"
        assert payload["params"]["to"] == TEST_CELLPHONE
        assert payload["params"]["session_id"] == str(session.session_id)
        assert payload["params"]["channel"] == MessageChannel.SMS.value
        assert payload["params"]["template"] == MessageTemplate.OFFER_APPROVED.value
        assert payload["params"]["event_key"] == MessageTemplate.OFFER_APPROVED.value

    def test_v1_salesforce_session_uses_merchant_cellphone(self) -> None:
        service, lambda_service = _service()
        session = build_v1_salesforce_session_response(
            merchant={"cellphone_number": "+27831112222"}
        )

        service.enqueue(
            session,
            MessageTemplate.SESSION_FAILED,
            event_key=MessageTemplate.SESSION_FAILED.value,
        )

        payload = lambda_service.invoke_lambda_function_async.call_args.kwargs[
            "payload"
        ]
        assert payload["params"]["to"] == "+27831112222"
        assert payload["params"]["template"] == MessageTemplate.SESSION_FAILED.value
        assert payload["params"]["channel"] == MessageChannel.SMS.value

    def test_v1_salesforce_session_without_cellphone_is_skipped(self) -> None:
        service, lambda_service = _service()
        session = build_v1_salesforce_session_response(merchant=None)

        service.enqueue(
            session,
            MessageTemplate.SESSION_FAILED,
            event_key=MessageTemplate.SESSION_FAILED.value,
        )

        lambda_service.invoke_lambda_function_async.assert_not_called()

    def test_explicit_event_key_and_context_are_passed_through(self) -> None:
        service, lambda_service = _service()
        session = build_test_session_response()

        service.enqueue(
            session,
            MessageTemplate.OFFER_APPROVED,
            event_key="offer_approved_resend",
            channel=MessageChannel.WHATSAPP,
            context={"offer_id": str(uuid4())},
        )

        params = lambda_service.invoke_lambda_function_async.call_args.kwargs[
            "payload"
        ]["params"]
        assert params["event_key"] == "offer_approved_resend"
        assert params["channel"] == MessageChannel.WHATSAPP.value
        assert "offer_id" in params["context"]

    def test_invoke_failure_is_swallowed(self) -> None:
        service, lambda_service = _service()
        lambda_service.invoke_lambda_function_async.side_effect = (
            OrchestratorServiceError("lambda down")
        )

        service.enqueue(
            build_test_session_response(),
            MessageTemplate.OFFER_APPROVED,
            event_key=MessageTemplate.OFFER_APPROVED.value,
        )

    def test_unexpected_failure_is_swallowed(self) -> None:
        service, lambda_service = _service()
        lambda_service.invoke_lambda_function_async.side_effect = RuntimeError("boom")

        service.enqueue(
            build_test_session_response(),
            MessageTemplate.OFFER_APPROVED,
            event_key=MessageTemplate.OFFER_APPROVED.value,
        )
