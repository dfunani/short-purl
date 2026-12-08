"""Concurrency integration tests against a real PostgreSQL instance.

These exercise the actual locking behaviour that the single-threaded tests can
only imply:

1. Concurrent doc-to-data response callbacks for one session must not lose each
   other's appends (row-lock read-modify-write).
2. Concurrent ``create_session`` calls for the same natural key must dedup to a
   single row (advisory-lock guarded check-then-insert).
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.database import SessionLocal
from app.database.models.sessions import Session as SessionModel
from app.mapping.models.requests.integrations import DocToDataWebhookRequest
from app.mapping.models.requests.sessions import CreateSessionRequest
from app.mapping.types import SessionType
from app.services.sessions import SessionService
from app.services.webhooks import WebhooksService
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_SALESFORCE_APPLICATION_ID,
    TEST_SALESFORCE_MERCHANT_ID,
)


def _doc_request(document_id: str, i: int) -> DocToDataWebhookRequest:
    return DocToDataWebhookRequest(
        event_type="callback",
        document_id=document_id,
        filename=f"doc-{i}.pdf",
        status="completed",
        s3_bucket="bucket",
        s3_key=f"doc/provider/{document_id}/doc-{i}.pdf",
        ocr_result_s3_key="result.json",
        error_message=None,
        timestamp=datetime.now().isoformat(),
        provider_name="spike",
    )


@pytest.mark.integration
class TestConcurrency:
    """Locking guarantees under real concurrent access."""

    def test_concurrent_response_appends_no_lost_updates(self, test_db: object) -> None:
        """N concurrent response callbacks each append exactly once (no lost updates)."""
        with SessionLocal() as db:
            created = SessionService(db, MagicMock(), MagicMock()).create_session(
                CreateSessionRequest(
                    partner_id=uuid4(),
                    merchant_id=TEST_SALESFORCE_MERCHANT_ID,
                    application_id=TEST_SALESFORCE_APPLICATION_ID,
                    opportunity_id="006TESTOPPORTUNITY",
                    session_type=SessionType.SALESFORCE,
                    consent=None,
                )
            )
            session_id = created.session_id

        n = 10
        doc_ids = [str(uuid4()) for _ in range(n)]

        # Register each document as an upload so the webhook guard accepts callbacks.
        with SessionLocal() as db:
            SessionService(db, MagicMock(), MagicMock()).update_session(
                session_id,
                data={
                    "uploads": [
                        {"document_id": did, "status": "received", "filename": f"doc-{i}.pdf"}
                        for i, did in enumerate(doc_ids)
                    ],
                    "responses": [],
                },
                uploads=n,
            )

        errors: list[Exception] = []

        def append(i: int) -> None:
            try:
                with SessionLocal() as db:
                    WebhooksService(SessionService(db, MagicMock(), MagicMock()), MagicMock()).update_document_response(
                        session_id, _doc_request(doc_ids[i], i)
                    )
            except Exception as e:  # noqa: BLE001 - surfaced via assertion below
                errors.append(e)

        with ThreadPoolExecutor(max_workers=n) as executor:
            list(executor.map(append, range(n)))

        assert not errors, f"unexpected errors: {errors}"

        with SessionLocal() as db:
            session = SessionService(db, MagicMock(), MagicMock()).get_session(session_id)
        assert session is not None
        assert len(session.data["responses"]) == n
        assert session.responses == n

    def test_concurrent_create_session_dedups_to_single_row(self, test_db: object) -> None:
        """v2 FAAS: concurrent creates for the same cellphone dedup to one session row."""
        payload = CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id=None,
            application_id=TEST_CELLPHONE,
            session_type=SessionType.FAAS,
            consent={
                "terms_and_conditions": "accepted",
                "privacy_policy": "accepted",
                "marketing_communications": "accepted",
            },
        )
        errors: list[Exception] = []

        def create(_: int) -> object | None:
            try:
                with SessionLocal() as db:
                    return SessionService(db, MagicMock(), MagicMock()).create_session(payload).session_id
            except Exception as e:  # noqa: BLE001 - surfaced via assertion below
                errors.append(e)
                return None

        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(create, range(5)))

        assert not errors, f"unexpected errors: {errors}"
        distinct_ids = {r for r in results if r is not None}
        assert len(distinct_ids) == 1

        with SessionLocal() as db:
            count = db.execute(
                select(func.count()).select_from(SessionModel).where(SessionModel.application_id == TEST_CELLPHONE)
            ).scalar_one()
        assert count == 1
