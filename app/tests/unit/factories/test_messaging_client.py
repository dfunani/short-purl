"""Unit tests for MessagingClientFactory."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.factories.messaging_client import MessagingClientFactory, get_messaging_client
from app.integration.messaging.base import MessagingClient
from app.integration.messaging.email import EmailMessagingClient
from app.integration.messaging.log import LogMessagingClient
from app.integration.messaging.sms import SmsMessagingClient
from app.integration.messaging.whatsapp import WhatsappMessagingClient
from app.mapping.models.messages import MessageResponse
from app.mapping.types import MessageChannel


def _message(channel: MessageChannel = MessageChannel.LOG) -> MessageResponse:
    return MessageResponse(
        id=uuid4(),
        session_id=uuid4(),
        channel=channel,
        recipient="+27821234567",
        template="session_failed",
        event_key="evt-1",
        context={},
        attempts=0,
        max_attempts=3,
    )


class _StubMessagingClient(MessagingClient):
    def send(self, message: MessageResponse) -> None:
        MessagingClient.send(self, message)


@pytest.mark.unit
class TestMessagingClientBase:
    def test_abstract_send_body_is_executable(self) -> None:
        _StubMessagingClient().send(_message())


@pytest.mark.unit
class TestMessagingClientFactory:
    def test_disabled_communications_returns_log_client(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.factories.messaging_client.app_secrets.is_communications_enabled",
            False,
        )
        client = MessagingClientFactory(MessageChannel.SMS).create()
        assert isinstance(client, LogMessagingClient)

    @pytest.mark.parametrize(
        ("channel", "expected"),
        [
            (MessageChannel.SMS, SmsMessagingClient),
            (MessageChannel.EMAIL, EmailMessagingClient),
            (MessageChannel.WHATSAPP, WhatsappMessagingClient),
            (MessageChannel.LOG, LogMessagingClient),
        ],
    )
    def test_enabled_returns_channel_client(
        self,
        channel: MessageChannel,
        expected: type,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            "app.factories.messaging_client.app_secrets.is_communications_enabled",
            True,
        )
        assert isinstance(MessagingClientFactory(channel).create(), expected)

    def test_unknown_channel_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.factories.messaging_client.app_secrets.is_communications_enabled",
            True,
        )
        factory = MessagingClientFactory(MessageChannel.SMS)
        factory.channel = MagicMock()  # type: ignore[assignment]
        with pytest.raises(ValueError, match="Unknown channel"):
            factory.create()

    def test_get_messaging_client_helper(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.factories.messaging_client.app_secrets.is_communications_enabled",
            False,
        )
        assert isinstance(get_messaging_client(MessageChannel.EMAIL), LogMessagingClient)

    def test_log_email_sms_clients_send(self) -> None:
        LogMessagingClient().send(_message(MessageChannel.LOG))
        EmailMessagingClient().send(_message(MessageChannel.EMAIL))
        SmsMessagingClient().send(_message(MessageChannel.SMS))
