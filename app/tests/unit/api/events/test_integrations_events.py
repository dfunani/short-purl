"""Unit tests for integration async event handlers."""

import json
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.integrations import handle_crm_call, handle_doc_to_data_webhook
from app.mapping.models.responses.crm import (
    CRMObjectResponse,
    CRMOpportunityUpdateResponse,
)
from app.mapping.types import (
    MessageChannel,
    MessageTemplate,
    OpportunityStage,
    SessionStatus,
    SessionType,
)
from app.tests.conftest import build_test_session_response
from app.utils.exceptions import SessionNotFoundError


def _session(data: dict[str, Any] | None = None, **overrides: Any):
    defaults: dict[str, Any] = {
        "status": SessionStatus.IN_PROGRESS.value,
        "uploads": 1,
        "responses": 1,
        "data": data or {"uploads": [], "responses": []},
    }
    defaults.update(overrides)
    return build_test_session_response(**defaults)


def _event(session_id: Any) -> dict[str, Any]:
    return {
        "params": {
            "session_id": str(session_id),
            "job_id": "job-1",
            "job_run_endpoint": "/run",
        }
    }


@pytest.mark.unit
class TestHandleDocToDataWebhook:
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_session_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session_id = uuid4()
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            handle_doc_to_data_webhook(
                {
                    "params": {
                        "session_id": str(session_id),
                        "job_id": "job-1",
                        "job_run_endpoint": "/run",
                    }
                }
            )

        mock_get_databricks_service.return_value.evaluate_documents.assert_not_called()

    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_no_successful_documents_sets_failed_status(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_FAILED"}],
            }
        )
        updated = build_test_session_response(status=SessionStatus.FAILED.value)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        result = handle_doc_to_data_webhook(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "job_id": "job-1",
                    "job_run_endpoint": "/run",
                }
            }
        )

        parsed = json.loads(result)
        assert parsed["status"] == SessionStatus.FAILED.value
        mock_get_databricks_service.return_value.evaluate_documents.assert_not_called()
        mock_session_svc.update_session.assert_called_once_with(
            session.session_id,
            status=SessionStatus.FAILED.value,
        )

    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_all_documents_successful_triggers_evaluation(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            }
        )
        updated = build_test_session_response(status=SessionStatus.EVALUATING.value)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_databricks_svc = mock_get_databricks_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "job_id": "job-1",
                    "job_run_endpoint": "/run",
                }
            }
        )

        mock_databricks_svc.evaluate_documents.assert_called_once_with("job-1", "/run")
        mock_session_svc.update_session.assert_called_once_with(
            session.session_id,
            status=SessionStatus.EVALUATING.value,
        )

    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_partial_documents_triggers_partial_evaluation(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session(
            {
                "uploads": [
                    {"filename": "a.pdf", "document_id": "doc-1"},
                    {"filename": "b.pdf", "document_id": "doc-2"},
                ],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            }
        )
        updated = build_test_session_response(status=SessionStatus.EVALUATING_PARTIAL.value)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "job_id": "job-1",
                    "job_run_endpoint": "/run",
                }
            }
        )

        mock_get_databricks_service.return_value.evaluate_documents.assert_called_once()
        mock_session_svc.update_session.assert_called_once_with(
            session.session_id,
            status=SessionStatus.EVALUATING_PARTIAL.value,
        )

    @patch("app.api.events.integrations.get_communications_service")
    @patch("app.api.events.integrations.alert_session_failed_outcome")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_zero_ocr_failure_alerts_session_failed(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_alert_session_failed: MagicMock,
        mock_get_communications_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.is_communications_enabled", True)
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_FAILED"}],
            }
        )
        updated = build_test_session_response(
            session_id=session.session_id,
            partner_id=session.partner_id,
            status=SessionStatus.FAILED.value,
            session_type=session.session_type,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated
        mock_comms = mock_get_communications_service.return_value

        result = handle_doc_to_data_webhook(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "job_id": "job-1",
                    "job_run_endpoint": "/run",
                }
            }
        )

        assert json.loads(result)["status"] == SessionStatus.FAILED.value
        mock_get_databricks_service.return_value.evaluate_documents.assert_not_called()
        mock_alert_session_failed.assert_called_once_with(
            session_id=str(session.session_id),
            reason="No successful OCR responses before evaluation for FAAS session",
            partner_id=str(session.partner_id),
            operation="evaluate",
        )
        mock_comms.enqueue.assert_called_once()
        assert mock_comms.enqueue.call_args.args[1] == MessageTemplate.PENDING_REVIEW
        assert mock_comms.enqueue.call_args.kwargs["channel"] == MessageChannel.WHATSAPP

    @patch("app.api.events.integrations.alert_session_failed_outcome")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_successful_evaluation_does_not_alert_session_failed(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_alert_session_failed: MagicMock,
    ) -> None:
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            }
        )
        updated = build_test_session_response(status=SessionStatus.EVALUATING.value)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "job_id": "job-1",
                    "job_run_endpoint": "/run",
                }
            }
        )

        mock_alert_session_failed.assert_not_called()

    @patch("app.api.events.integrations.time.sleep")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_waits_for_ocr_responses_then_evaluates(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        pending = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [],
            },
            responses=0,
        )
        ready = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            },
            session_id=pending.session_id,
            partner_id=pending.partner_id,
            responses=1,
        )
        updated = build_test_session_response(
            session_id=pending.session_id,
            status=SessionStatus.EVALUATING.value,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.side_effect = [pending, ready]
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(pending.session_id))

        mock_sleep.assert_called_once_with(10)
        mock_get_databricks_service.return_value.evaluate_documents.assert_called_once_with("job-1", "/run")
        assert mock_session_svc.get_session.call_count == 2

    @patch("app.api.events.integrations.time.sleep")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_wait_timeout_finalizes_when_responses_still_incomplete(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations._OCR_WAIT_ATTEMPTS", 2)
        pending = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [],
            },
            responses=0,
        )
        updated = build_test_session_response(
            session_id=pending.session_id,
            partner_id=pending.partner_id,
            status=SessionStatus.FAILED.value,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = pending
        mock_session_svc.update_session.return_value = updated

        with patch("app.api.events.integrations.alert_session_failed_outcome"):
            result = handle_doc_to_data_webhook(_event(pending.session_id))

        assert json.loads(result)["status"] == SessionStatus.FAILED.value
        assert mock_sleep.call_count == 2
        assert mock_session_svc.get_session.call_count == 3
        mock_get_databricks_service.return_value.evaluate_documents.assert_not_called()

    @patch("app.api.events.integrations.alert_orchestrator_failure")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_databricks_failure_alerts_and_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_alert_failure: MagicMock,
    ) -> None:
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            }
        )
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = session
        mock_get_databricks_service.return_value.evaluate_documents.side_effect = RuntimeError("databricks down")

        with pytest.raises(RuntimeError, match="databricks down"):
            handle_doc_to_data_webhook(_event(session.session_id))

        mock_alert_failure.assert_called_once()
        assert mock_alert_failure.call_args.kwargs["session_id"] == str(session.session_id)
        assert mock_alert_failure.call_args.kwargs["operation"] == "evaluate"
        mock_get_session_service.return_value.update_session.assert_not_called()

    @patch("app.api.events.integrations.get_communications_service")
    @patch("app.api.events.integrations.alert_session_failed_outcome")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_zero_ocr_skips_enqueue_when_communications_disabled(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_alert_session_failed: MagicMock,
        mock_get_communications_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.is_communications_enabled", False)
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_FAILED"}],
            }
        )
        updated = build_test_session_response(
            session_id=session.session_id,
            partner_id=session.partner_id,
            status=SessionStatus.FAILED.value,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(session.session_id))

        mock_alert_session_failed.assert_called_once()
        mock_get_communications_service.assert_not_called()

    @patch("app.api.events.integrations.get_communications_service")
    @patch("app.api.events.integrations.alert_session_failed_outcome")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_zero_ocr_uses_log_channel_for_salesforce(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_alert_session_failed: MagicMock,
        mock_get_communications_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.is_communications_enabled", True)
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_FAILED"}],
            },
            session_type=SessionType.SALESFORCE.value,
        )
        updated = build_test_session_response(
            session_id=session.session_id,
            partner_id=session.partner_id,
            status=SessionStatus.FAILED.value,
            session_type=SessionType.SALESFORCE.value,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(session.session_id))

        mock_alert_session_failed.assert_not_called()
        mock_get_communications_service.return_value.enqueue.assert_called_once()
        assert mock_get_communications_service.return_value.enqueue.call_args.kwargs["channel"] == MessageChannel.LOG

    @patch("app.api.events.integrations.get_lambda_service")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_successful_evaluation_schedules_crm_update_when_enabled(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.enable_crm_update", True)
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            }
        )
        updated = build_test_session_response(status=SessionStatus.EVALUATING.value)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(session.session_id))

        mock_get_databricks_service.return_value.evaluate_documents.assert_called_once_with("job-1", "/run")
        mock_get_lambda_service.assert_called_once()
        mock_get_lambda_service.return_value.invoke_lambda_function_async.assert_called_once_with(
            function_name="faas-s2o-orchestrator-test",
            payload={
                "event_type": "async",
                "async_function": "app.api.events.integrations.handle_crm_call",
                "params": {
                    "session_id": str(session.session_id),
                    "stage": OpportunityStage.BANK_STATEMENTS_SUBMITTED.value,
                },
            },
        )

    @patch("app.api.events.integrations.get_lambda_service")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_reviewed_session_does_not_update_opportunity(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.enable_crm_update", True)
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            },
            status=SessionStatus.REVIEWED.value,
        )
        updated = build_test_session_response(
            session_id=session.session_id,
            status=SessionStatus.EVALUATING.value,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(session.session_id))

        mock_get_databricks_service.return_value.evaluate_documents.assert_called_once()
        mock_get_lambda_service.assert_not_called()
        mock_session_svc.update_session.assert_called_once_with(
            session.session_id,
            status=SessionStatus.EVALUATING.value,
        )

    @patch("app.api.events.integrations.get_lambda_service")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_evaluating_session_does_not_reset_bank_statements_submitted(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.enable_crm_update", True)
        session = _session(
            {
                "uploads": [{"filename": "a.pdf", "document_id": "doc-1"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            },
            status=SessionStatus.EVALUATING.value,
        )
        updated = build_test_session_response(
            session_id=session.session_id,
            status=SessionStatus.EVALUATING.value,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(session.session_id))

        mock_get_lambda_service.assert_not_called()

    @patch("app.api.events.integrations.get_lambda_service")
    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_databricks_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_insufficient_statements_still_update_the_opportunity(
        self,
        mock_get_session_service: MagicMock,
        mock_get_databricks_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.integrations.app_secrets.enable_crm_update", True)
        session = _session(
            {
                "uploads": [
                    {"filename": "a.pdf", "document_id": "doc-1"},
                    {"filename": "b.pdf", "document_id": "doc-2"},
                ],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            }
        )
        updated = build_test_session_response(status=SessionStatus.EVALUATING_PARTIAL.value)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_doc_to_data_webhook(_event(session.session_id))

        stage = mock_get_lambda_service.return_value.invoke_lambda_function_async.call_args.kwargs["payload"]["params"][
            "stage"
        ]
        assert stage == OpportunityStage.INSUFFICIENT_BANK_STATEMENTS.value

    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_merchant_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_updates_session_cases_for_stage(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session(
            status=SessionStatus.EVALUATING.value,
            opportunity_id="006TESTOPPORTUNITY",
            cases={"008OLDCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value},
        )
        updated = build_test_session_response(
            session_id=session.session_id,
            opportunity_id="006TESTOPPORTUNITY",
            cases={
                "008OLDCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value,
                "008NEWCASE": OpportunityStage.INSUFFICIENT_BANK_STATEMENTS.value,
            },
        )
        opportunity_response = CRMOpportunityUpdateResponse(
            opportunity=CRMObjectResponse(id="006TESTOPPORTUNITY", status="updated"),
            case=CRMObjectResponse(id="008NEWCASE", status="updated"),
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_merchant = mock_get_merchant_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_merchant.process_crm_opportunity_update.return_value = opportunity_response
        mock_session_svc.update_session.return_value = updated

        result = handle_crm_call(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "stage": OpportunityStage.INSUFFICIENT_BANK_STATEMENTS.value,
                }
            }
        )

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        assert parsed["cases"]["008NEWCASE"] == OpportunityStage.INSUFFICIENT_BANK_STATEMENTS.value
        mock_merchant.process_crm_opportunity_update.assert_called_once_with(
            session,
            stage=OpportunityStage.INSUFFICIENT_BANK_STATEMENTS,
        )
        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            cases={
                "008OLDCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value,
                "008NEWCASE": OpportunityStage.INSUFFICIENT_BANK_STATEMENTS.value,
            },
        )

    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_merchant_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_bank_statements_submitted_does_not_record_a_case(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session(
            status=SessionStatus.EVALUATING.value,
            opportunity_id="006TESTOPPORTUNITY",
            cases={"008OLDCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value},
        )
        opportunity_response = CRMOpportunityUpdateResponse(
            opportunity=CRMObjectResponse(id="006TESTOPPORTUNITY", status="updated"),
            case=None,
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_merchant = mock_get_merchant_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_merchant.process_crm_opportunity_update.return_value = opportunity_response

        result = handle_crm_call(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "stage": OpportunityStage.BANK_STATEMENTS_SUBMITTED.value,
                }
            }
        )

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        assert parsed["cases"] == {"008OLDCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value}
        mock_merchant.process_crm_opportunity_update.assert_called_once_with(
            session,
            stage=OpportunityStage.BANK_STATEMENTS_SUBMITTED,
        )
        mock_session_svc.update_session.assert_not_called()

    @patch("app.api.events.integrations.SessionLocal")
    @patch("app.api.events.integrations.get_merchant_service")
    @patch("app.api.events.integrations.get_session_service")
    def test_replayed_bank_statements_submitted_does_not_update_salesforce(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session(
            status=SessionStatus.EVALUATING.value,
            opportunity_id="006TESTOPPORTUNITY",
            cases={"008OLDCASE": OpportunityStage.BANK_STATEMENTS_SUBMITTED.value},
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_merchant = mock_get_merchant_service.return_value
        mock_session_svc.get_session.return_value = session

        result = handle_crm_call(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "stage": OpportunityStage.BANK_STATEMENTS_SUBMITTED.value,
                }
            }
        )

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        mock_merchant.process_crm_opportunity_update.assert_not_called()
        mock_session_svc.update_session.assert_not_called()
