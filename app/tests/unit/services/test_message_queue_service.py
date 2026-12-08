"""Unit tests for ``MessageQueueService``.

``handle_new_message`` only queues and kicks; ``claim_due`` + ``send_claimed``
are the worker path. No real transport is exercised — ``get_messaging_client``
is patched with a mock sender. Session ``communications`` updates go through
``SessionService.get_session`` + ``update_session``. The constructor session is
for enqueue/claim; worker threads open their own ``SessionLocal`` for each send.
"""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.mapping.models.messages import MessageEventParams, MessageResponse
from app.mapping.types import CommunicationStatus, MessageChannel, MessageTemplate
from app.services.messages import BATCH_SIZE, MessageQueueService
from app.utils.exceptions import MessageAlreadyQueuedError


def _params(session_id=None, **overrides) -> MessageEventParams:
    data = {
        "session_id": session_id or uuid4(),
        "to": "+27821234567",
        "channel": MessageChannel.SMS.value,
        "template": MessageTemplate.OFFER_APPROVED.value,
        "event_key": MessageTemplate.OFFER_APPROVED.value,
        "context": {},
    }
    data.update(overrides)
    return MessageEventParams.model_validate(data)


def _message_row(**overrides) -> MagicMock:
    row = MagicMock()
    row.id = overrides.get("id", uuid4())
    row.session_id = overrides.get("session_id", uuid4())
    row.channel = overrides.get("channel", MessageChannel.SMS.value)
    row.recipient = overrides.get("recipient", "+27821234567")
    row.template = overrides.get("template", MessageTemplate.OFFER_APPROVED.value)
    row.event_key = overrides.get("event_key", MessageTemplate.OFFER_APPROVED.value)
    row.context = overrides.get("context", {})
    row.attempts = overrides.get("attempts", 0)
    row.max_attempts = overrides.get("max_attempts", 3)
    return row


def _claimed(**overrides) -> MessageResponse:
    data = {
        "id": uuid4(),
        "session_id": uuid4(),
        "channel": MessageChannel.SMS,
        "recipient": "+27821234567",
        "template": MessageTemplate.OFFER_APPROVED.value,
        "event_key": MessageTemplate.OFFER_APPROVED.value,
        "context": {},
        "attempts": 0,
        "max_attempts": 3,
    }
    data.update(overrides)
    return MessageResponse(**data)


def _session_with_comms(existing: dict | None = None) -> MagicMock:
    session = MagicMock()
    session.communications = existing
    return session


def _service(db: MagicMock | None = None, lambda_service: MagicMock | None = None) -> MessageQueueService:
    return MessageQueueService(db or MagicMock(), lambda_service or MagicMock())


def _run_claimed(service: MessageQueueService, batch: list[MessageResponse]) -> None:
    """Mirror the event split: claim path mocked via serialiser, then send."""
    service.send_claimed(batch)


@pytest.mark.unit
class TestHandleNewMessage:
    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_inserts_new_message_and_stamps_requested(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        session_id = uuid4()
        message_id = uuid4()
        db = MagicMock()
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        serialiser = mock_serialiser_cls.return_value
        serialiser.insert.return_value = _message_row(
            id=message_id,
            session_id=session_id,
            channel=MessageChannel.SMS.value,
            template=MessageTemplate.OFFER_APPROVED.value,
        )
        session_service = mock_get_session_service.return_value
        session_service.get_session.return_value = _session_with_comms()
        service = _service(db)

        result = service.handle_new_message(_params(session_id))

        assert isinstance(result, MessageResponse)
        assert result.id == message_id
        mock_serialiser_cls.assert_called_once_with(db)
        insert_kwargs = serialiser.insert.call_args
        assert insert_kwargs.args[0].session_id == session_id
        assert insert_kwargs.args[0].event_key == MessageTemplate.OFFER_APPROVED.value

        session_service.get_session.assert_called_once_with(session_id, lock=True)
        update_kwargs = session_service.update_session.call_args.kwargs
        assert update_kwargs["lock"] is False
        entry = update_kwargs["communications"][str(message_id)]
        assert entry["status"] == CommunicationStatus.REQUESTED.value
        assert entry["channel"] == MessageChannel.SMS.value
        assert entry["template"] == MessageTemplate.OFFER_APPROVED.value
        assert "timestamp" in entry

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_kicks_the_worker(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_serialiser_cls.return_value.insert.return_value = _message_row()
        mock_get_session_service.return_value.get_session.return_value = _session_with_comms()
        lambda_service = MagicMock()
        service = _service(lambda_service=lambda_service)

        service.handle_new_message(_params())

        payload = lambda_service.invoke_lambda_function_async.call_args.kwargs["payload"]
        assert payload["event_type"] == "async"
        assert payload["async_function"] == "app.api.events.messages.process_message_batch"

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_failed_kick_does_not_raise(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_serialiser_cls.return_value.insert.return_value = _message_row()
        mock_get_session_service.return_value.get_session.return_value = _session_with_comms()
        lambda_service = MagicMock()
        lambda_service.invoke_lambda_function_async.side_effect = RuntimeError("no lambda")
        service = _service(lambda_service=lambda_service)

        assert service.handle_new_message(_params()) is not None

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_patch_failure_still_kicks_worker(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_serialiser_cls.return_value.insert.return_value = _message_row(
            channel=MessageChannel.SMS.value,
            template=MessageTemplate.OFFER_APPROVED.value,
        )
        mock_get_session_service.return_value.get_session.side_effect = RuntimeError("session gone")
        lambda_service = MagicMock()
        service = _service(lambda_service=lambda_service)

        assert service.handle_new_message(_params()) is not None
        lambda_service.invoke_lambda_function_async.assert_called_once()

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.MessageSerialiser")
    def test_duplicate_raises_already_queued(
        self,
        mock_serialiser_cls: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        serialiser = mock_serialiser_cls.return_value
        serialiser.insert.side_effect = MessageAlreadyQueuedError("already queued")
        lambda_service = MagicMock()
        service = _service(lambda_service=lambda_service)

        with pytest.raises(MessageAlreadyQueuedError):
            service.handle_new_message(_params())

        mock_get_session_service.return_value.get_session.assert_not_called()
        mock_get_session_service.return_value.update_session.assert_not_called()
        lambda_service.invoke_lambda_function_async.assert_not_called()


@pytest.mark.unit
class TestClaimAndSend:
    @patch("app.services.messages.MessageSerialiser")
    def test_claims_without_reclaim(
        self,
        mock_serialiser_cls: MagicMock,
    ) -> None:
        db = MagicMock()
        serialiser = mock_serialiser_cls.return_value
        serialiser.claim_batch.return_value = []
        service = _service(db)

        assert service.claim_due() == []
        mock_serialiser_cls.assert_called_once_with(db)
        serialiser.reclaim_stuck.assert_not_called()
        serialiser.claim_batch.assert_called_once_with(limit=BATCH_SIZE)

    @patch("app.services.messages.logger")
    def test_send_claimed_empty_logs_and_returns(self, mock_logger: MagicMock) -> None:
        service = _service()

        assert service.send_claimed([]) is None
        mock_logger.warning.assert_called_once_with("No messages to send")

    @patch("app.services.messages.MessageSerialiser")
    def test_reclaim_stuck_delegates_to_serialiser(
        self,
        mock_serialiser_cls: MagicMock,
    ) -> None:
        db = MagicMock()
        reclaimed = [_claimed()]
        mock_serialiser_cls.return_value.reclaim_stuck.return_value = reclaimed
        service = _service(db)

        assert service.reclaim_stuck() == reclaimed
        mock_serialiser_cls.assert_called_once_with(db)
        mock_serialiser_cls.return_value.reclaim_stuck.assert_called_once_with()

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.get_messaging_client")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_successful_send_marks_sent(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_client: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        message = _claimed()
        serialiser = mock_serialiser_cls.return_value
        sender = MagicMock()
        mock_get_client.return_value = sender
        session_service = mock_get_session_service.return_value
        session_service.get_session.return_value = _session_with_comms()
        service = _service()

        _run_claimed(service, [message])

        mock_get_client.assert_called_once_with(message.channel)
        sender.send.assert_called_once_with(message=message)
        serialiser.mark_sent.assert_called_once_with(message.id)
        update_kwargs = session_service.update_session.call_args.kwargs
        assert update_kwargs["lock"] is False
        assert update_kwargs["communications"][str(message.id)]["status"] == CommunicationStatus.SENT.value

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.get_messaging_client")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_failed_send_with_attempts_left_retries_and_leaves_requested(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_client: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        message = _claimed(attempts=1)
        serialiser = mock_serialiser_cls.return_value
        sender = MagicMock()
        sender.send.side_effect = RuntimeError("transport down")
        mock_get_client.return_value = sender
        service = _service()

        _run_claimed(service, [message])

        serialiser.mark_retry.assert_called_once_with(message.id, 2, "transport down")
        serialiser.mark_failed.assert_not_called()
        mock_get_session_service.return_value.update_session.assert_not_called()

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.get_messaging_client")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_exhausted_retries_marks_failed_on_row_and_map(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_client: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        # Third send (attempts already 2) exhausts max_attempts=3.
        message = _claimed(attempts=2)
        serialiser = mock_serialiser_cls.return_value
        sender = MagicMock()
        sender.send.side_effect = RuntimeError("transport down")
        mock_get_client.return_value = sender
        session_service = mock_get_session_service.return_value
        session_service.get_session.return_value = _session_with_comms()
        service = _service()

        _run_claimed(service, [message])

        serialiser.mark_failed.assert_called_once_with(message.id, 3, "transport down")
        serialiser.mark_retry.assert_not_called()
        update_kwargs = session_service.update_session.call_args.kwargs
        assert update_kwargs["lock"] is False
        assert update_kwargs["communications"][str(message.id)]["status"] == CommunicationStatus.FAILED.value

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.get_messaging_client")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_messaging_client_error_marks_retry_when_attempts_remain(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_client: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        """Factory/client errors are inside the send try and follow retry rules."""
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        message = _claimed(attempts=0)
        serialiser = mock_serialiser_cls.return_value
        mock_get_client.side_effect = ValueError("Unknown channel: bogus")
        service = _service()

        _run_claimed(service, [message])

        serialiser.mark_retry.assert_called_once_with(message.id, 1, "Unknown channel: bogus")
        serialiser.mark_failed.assert_not_called()
        mock_get_session_service.return_value.update_session.assert_not_called()

    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.get_messaging_client")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_each_send_uses_its_own_database_session(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_client: MagicMock,
        mock_get_session_service: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        batch = [_claimed(), _claimed(), _claimed()]
        mock_get_client.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = _session_with_comms()
        service = _service()

        _run_claimed(service, batch)

        # One SessionLocal per send + one inside _patch_status.
        assert mock_session_local.call_count == len(batch) * 2

    @patch("app.services.messages.logger")
    @patch("app.services.messages.get_session_service")
    @patch("app.services.messages.get_messaging_client")
    @patch("app.services.messages.MessageSerialiser")
    @patch("app.services.messages.SessionLocal")
    def test_worker_exception_is_logged(
        self,
        mock_session_local: MagicMock,
        mock_serialiser_cls: MagicMock,
        mock_get_client: MagicMock,
        mock_get_session_service: MagicMock,
        mock_logger: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.side_effect = RuntimeError("db boom")
        message = _claimed()
        mock_get_client.return_value = MagicMock()
        service = _service()

        assert service.send_claimed([message]) is None
        mock_logger.error.assert_called()
        assert mock_logger.error.call_args.args[0] == "Message worker failed"
