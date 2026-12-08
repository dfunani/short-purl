"""Unit tests for the communications queue async event handlers.

These are thin facades — the entry points ``app.api.events.messages.handle_new_message``
and ``process_message_batch`` are dynamically imported by feba by module path, so
they must stay here, but all queue/worker logic lives in ``MessageQueueService``
(``app/tests/unit/services/test_message_queue_service.py``).
"""

import json
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.messages import (
    handle_new_message,
    process_message_batch,
    reclaim_stuck_messages,
)
from app.mapping.models.messages import MessageEventParams, MessageResponse
from app.mapping.types import MessageChannel, MessageTemplate


def _claimed() -> MessageResponse:
    return MessageResponse(
        id=uuid4(),
        session_id=uuid4(),
        channel=MessageChannel.SMS,
        recipient="+27821234567",
        template=MessageTemplate.OFFER_APPROVED.value,
        event_key=MessageTemplate.OFFER_APPROVED.value,
        context={},
        attempts=0,
        max_attempts=3,
    )


@pytest.mark.unit
class TestHandleNewMessageFacade:
    @patch("app.api.events.messages.get_message_queue_service")
    @patch("app.api.events.messages.SessionLocal")
    def test_delegates_params_to_service(
        self,
        mock_session_local: MagicMock,
        mock_get_service: MagicMock,
    ) -> None:
        db = MagicMock()
        mock_session_local.return_value.__enter__.return_value = db
        service = mock_get_service.return_value
        response = MagicMock()
        response.model_dump_json.return_value = '{"id":"message-id"}'
        service.handle_new_message.return_value = response
        session_id = uuid4()
        event: dict[str, Any] = {
            "params": {
                "session_id": str(session_id),
                "to": "+27821234567",
                "channel": MessageChannel.SMS.value,
                "template": MessageTemplate.OFFER_APPROVED.value,
                "event_key": MessageTemplate.OFFER_APPROVED.value,
                "context": {},
            }
        }

        result = handle_new_message(event)

        mock_get_service.assert_called_once_with(db)
        service.handle_new_message.assert_called_once()
        params = service.handle_new_message.call_args.args[0]
        assert isinstance(params, MessageEventParams)
        assert params.session_id == session_id
        assert params.to == "+27821234567"
        assert params.template == MessageTemplate.OFFER_APPROVED
        assert result == '{"id":"message-id"}'


@pytest.mark.unit
class TestProcessMessageBatchFacade:
    @patch("app.api.events.messages.get_message_queue_service")
    @patch("app.api.events.messages.SessionLocal")
    def test_claims_then_sends_after_closing_session(
        self,
        mock_session_local: MagicMock,
        mock_get_service: MagicMock,
    ) -> None:
        db = MagicMock()
        mock_session_local.return_value.__enter__.return_value = db
        batch = [_claimed()]
        service = mock_get_service.return_value
        service.claim_due.return_value = batch

        result = process_message_batch({})

        mock_get_service.assert_called_once_with(db)
        service.claim_due.assert_called_once_with()
        mock_session_local.return_value.__exit__.assert_called_once()
        service.send_claimed.assert_called_once_with(batch)
        assert result == json.dumps(
            [message.model_dump(mode="json") for message in batch]
        )


@pytest.mark.unit
class TestReclaimStuckMessagesFacade:
    @patch("app.api.events.messages.get_message_queue_service")
    @patch("app.api.events.messages.SessionLocal")
    def test_delegates_to_service(
        self,
        mock_session_local: MagicMock,
        mock_get_service: MagicMock,
    ) -> None:
        db = MagicMock()
        mock_session_local.return_value.__enter__.return_value = db
        reclaimed = [_claimed()]
        mock_get_service.return_value.reclaim_stuck.return_value = reclaimed

        result = reclaim_stuck_messages({})

        mock_get_service.assert_called_once_with(db)
        mock_get_service.return_value.reclaim_stuck.assert_called_once_with()
        assert result == json.dumps(
            [message.model_dump(mode="json") for message in reclaimed]
        )
