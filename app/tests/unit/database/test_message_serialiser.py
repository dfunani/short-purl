"""Unit tests for MessageSerialiser.

Like ``SessionSerialiser``, the serialiser is constructed with an injected
SQLAlchemy ``Session`` and uses it directly, so a ``MagicMock`` session lets us
assert query/commit behaviour without a real database.
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.database.serialisers.messages import RETRY_BACKOFF, MessageSerialiser
from app.mapping.models.messages import MessageEventParams
from app.mapping.types import MessageChannel, MessageStatus, MessageTemplate
from app.utils.exceptions import MessageAlreadyQueuedError


def _claimed_row(**overrides):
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


def _request(**overrides) -> MessageEventParams:
    data = {
        "session_id": overrides.pop("session_id", uuid4()),
        "to": "+27821234567",
        "channel": MessageChannel.SMS.value,
        "template": MessageTemplate.OFFER_APPROVED.value,
        "event_key": MessageTemplate.OFFER_APPROVED.value,
        "context": {},
    }
    data.update(overrides)
    return MessageEventParams.model_validate(data)


@pytest.mark.unit
class TestMessageSerialiserInsert:
    def test_insert_queues_new_message(self) -> None:
        db = MagicMock()
        db.execute.side_effect = [
            MagicMock(),  # advisory lock
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
        ]
        session_id = uuid4()
        request = _request(session_id=session_id)

        message = MessageSerialiser(db).insert(request)

        assert message is not None
        assert message.status == MessageStatus.NEW.value
        assert message.session_id == session_id
        assert message.context == {}
        db.add.assert_called_once_with(message)
        db.commit.assert_called_once()
        db.refresh.assert_called_once_with(message)
        assert db.execute.call_count == 2

    def test_insert_takes_advisory_lock_before_lookup(self) -> None:
        db = MagicMock()
        db.execute.side_effect = [
            MagicMock(),
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
        ]
        request = _request()

        MessageSerialiser(db).insert(request)

        lock_sql = str(db.execute.call_args_list[0].args[0].compile(dialect=postgresql.dialect()))
        assert "pg_advisory_xact_lock" in lock_sql

    def test_duplicate_event_key_raises(self) -> None:
        db = MagicMock()
        existing = _claimed_row()
        db.execute.side_effect = [
            MagicMock(),
            MagicMock(scalar_one_or_none=MagicMock(return_value=existing)),
        ]

        with pytest.raises(MessageAlreadyQueuedError, match="already queued"):
            MessageSerialiser(db).insert(_request(session_id=existing.session_id, event_key=existing.event_key))

        db.add.assert_not_called()
        db.commit.assert_not_called()


@pytest.mark.unit
class TestMessageSerialiserClaim:
    def test_claim_batch_marks_processing_and_commits_before_returning(self) -> None:
        db = MagicMock()
        row = _claimed_row()
        db.execute.return_value = MagicMock(**{"scalars.return_value.all.return_value": [row]})

        claimed = MessageSerialiser(db).claim_batch(limit=5)

        assert [message.id for message in claimed] == [row.id]
        assert claimed[0].recipient == row.recipient
        assert claimed[0].attempts == 0
        assert db.execute.call_count == 1
        db.commit.assert_called_once()

        claim_query = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
        assert "FOR UPDATE" in claim_query
        assert "SKIP LOCKED" in claim_query
        assert "RETURNING" in claim_query

        update_values = db.execute.call_args.args[0].compile().params
        assert update_values["status"] == MessageStatus.PROCESSING.value

    def test_claim_batch_empty_does_not_log(self) -> None:
        db = MagicMock()
        db.execute.return_value = MagicMock(**{"scalars.return_value.all.return_value": []})

        assert MessageSerialiser(db).claim_batch() == []
        assert db.execute.call_count == 1
        db.commit.assert_called_once()

    def test_reclaim_stuck_returns_processing_rows_to_new(self) -> None:
        db = MagicMock()
        row = _claimed_row()
        db.execute.return_value = MagicMock(**{"scalars.return_value.all.return_value": [row]})

        reclaimed = MessageSerialiser(db).reclaim_stuck(older_than=timedelta(minutes=30))

        assert [message.id for message in reclaimed] == [row.id]
        params = db.execute.call_args.args[0].compile().params
        assert params["status"] == MessageStatus.NEW.value
        assert "RETURNING" in str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
        db.commit.assert_called_once()


@pytest.mark.unit
class TestMessageSerialiserStatusUpdates:
    def test_mark_sent_stamps_sent_at_and_clears_error(self) -> None:
        db = MagicMock()

        MessageSerialiser(db).mark_sent(uuid4())

        params = db.execute.call_args.args[0].compile().params
        assert params["status"] == MessageStatus.SENT.value
        assert params["last_error"] is None
        db.commit.assert_called_once()

    @pytest.mark.parametrize(("attempts", "expected"), list(enumerate(RETRY_BACKOFF, start=1)))
    def test_mark_retry_applies_backoff_ladder(self, attempts: int, expected: timedelta) -> None:
        db = MagicMock()

        MessageSerialiser(db).mark_retry(uuid4(), attempts, "transport down")

        params = db.execute.call_args.args[0].compile().params
        assert params["status"] == MessageStatus.NEW.value
        assert params["attempts"] == attempts
        assert params["last_error"] == "transport down"
        # ``next_attempt_at`` is stamped in Python, so allow a small clock delta.
        delay = params["next_attempt_at"] - datetime.now().astimezone()
        assert abs(delay - expected) < timedelta(seconds=5)

    def test_mark_failed_records_last_error(self) -> None:
        db = MagicMock()

        MessageSerialiser(db).mark_failed(uuid4(), 3, "exhausted")

        params = db.execute.call_args.args[0].compile().params
        assert params["status"] == MessageStatus.FAILED.value
        assert params["attempts"] == 3
        assert params["last_error"] == "exhausted"
