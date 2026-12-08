"""Unit tests for S2O Slack alert classification and suppression."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app.utils.alerting import (
    alert_comms_enqueue_failure,
    alert_db_auth_retry,
    alert_document_upload_item_failure,
    alert_orchestrator_failure,
    alert_pending_review,
    classify_orchestrator_error,
    partner_id_from_value,
    should_alert_exception,
)
from app.utils.exceptions import (
    BureauServiceError,
    CRMError,
    DependencyError,
    DocumentNotFoundError,
    OfferNotFoundError,
    OrchestratorServiceError,
    OTPServiceError,
    OTPVerificationError,
    SessionNotFoundError,
    SessionUpdateError,
)

pytestmark = pytest.mark.unit


def test_partner_id_from_value() -> None:
    assert partner_id_from_value("abc") == "abc"
    assert partner_id_from_value(None) is None
    assert partner_id_from_value("") is None


def test_should_not_alert_expected_client_errors() -> None:
    assert should_alert_exception(OTPVerificationError("bad otp")) is False
    assert should_alert_exception(SessionNotFoundError("missing")) is False
    assert should_alert_exception(OfferNotFoundError("no offer")) is False
    assert should_alert_exception(DocumentNotFoundError("no doc")) is False
    assert should_alert_exception(SessionUpdateError("conflict")) is False
    assert should_alert_exception(HTTPException(status_code=404, detail="nope")) is False
    assert (
        should_alert_exception(RequestValidationError([{"loc": ("body",), "msg": "x", "type": "value_error"}])) is False
    )


def test_should_alert_operational_failures() -> None:
    assert should_alert_exception(OTPServiceError("otp down")) is True
    assert should_alert_exception(OrchestratorServiceError("boom")) is True
    assert should_alert_exception(RuntimeError("unexpected")) is True
    assert should_alert_exception(HTTPException(status_code=500, detail="oops")) is True


def test_classify_otp_service() -> None:
    detail_type, summary, _ = classify_orchestrator_error(OTPServiceError("down"), operation="otp_send")
    assert detail_type == "S2OOtpFailed"
    assert "OTP" in summary


def test_classify_evaluation_operation() -> None:
    detail_type, summary, _ = classify_orchestrator_error(
        OrchestratorServiceError("job failed"),
        operation="evaluate",
    )
    assert detail_type == "S2OEvaluationFailed"
    assert "evaluat" in summary.lower()


def test_classify_unexpected() -> None:
    detail_type, _summary, _ = classify_orchestrator_error(RuntimeError("x"), operation="async")
    assert detail_type == "S2OUnexpectedError"


def test_classify_by_exception_type_when_operation_unknown() -> None:
    assert classify_orchestrator_error(OTPServiceError("down"), operation=None)[0] == "S2OOtpFailed"
    assert classify_orchestrator_error(CRMError("crm"), operation="unknown")[0] == "S2OCrmFailed"
    assert classify_orchestrator_error(BureauServiceError("bureau"), operation="")[0] == "S2OBureauFailed"
    assert classify_orchestrator_error(DependencyError("dep"), operation="other")[0] == "S2ODependencyFailed"
    assert classify_orchestrator_error(OrchestratorServiceError("svc"), operation="other")[0] == "S2OOrchestratorError"
    assert classify_orchestrator_error(RuntimeError("x"), operation=None)[0] == "S2OUnexpectedError"


def test_alert_session_failed_outcome_emits_high() -> None:
    from app.utils.alerting import alert_session_failed_outcome

    with patch("app.utils.alerting.safe_emit_s2o_event", return_value=True) as mock_emit:
        assert (
            alert_session_failed_outcome(
                session_id="s1",
                reason="No successful OCR responses",
                partner_id="p1",
            )
            is True
        )
    assert mock_emit.call_args.args[0] == "S2OSessionFailed"
    assert mock_emit.call_args.kwargs["severity"] == "high"
    assert mock_emit.call_args.kwargs["session_id"] == "s1"


def test_alert_orchestrator_failure_skips_client_errors() -> None:
    with patch("app.utils.alerting.emit_s2o_failure") as mock_emit:
        assert alert_orchestrator_failure(OTPVerificationError("bad"), operation="otp_verify") is False
    mock_emit.assert_not_called()


def test_alert_orchestrator_failure_emits_for_ops_errors() -> None:
    with patch("app.utils.alerting.emit_s2o_failure", return_value=True) as mock_emit:
        assert (
            alert_orchestrator_failure(
                OTPServiceError("down"),
                operation="otp_send",
                partner_id="p1",
                session_id="s1",
            )
            is True
        )
    assert mock_emit.call_args.args[0] == "S2OOtpFailed"
    assert mock_emit.call_args.kwargs["partner_id"] == "p1"
    assert mock_emit.call_args.kwargs["session_id"] == "s1"


def test_alert_comms_enqueue_failure_is_medium() -> None:
    with patch("app.utils.alerting.safe_emit_s2o_event", return_value=True) as mock_emit:
        assert (
            alert_comms_enqueue_failure(
                RuntimeError("invoke failed"),
                session_id="s1",
                template="session_failed",
                partner_id="p1",
            )
            is True
        )
    assert mock_emit.call_args.args[0] == "S2OCommsEnqueueFailed"
    assert mock_emit.call_args.kwargs["severity"] == "medium"
    assert "session_failed" in mock_emit.call_args.kwargs["message"]


def test_alert_document_upload_item_failure_is_medium() -> None:
    with patch("app.utils.alerting.safe_emit_s2o_event", return_value=True) as mock_emit:
        alert_document_upload_item_failure(
            RuntimeError("upload boom"),
            session_id="s1",
            filename="bank.pdf",
        )
    assert mock_emit.call_args.args[0] == "S2ODocumentUploadItemFailed"
    assert mock_emit.call_args.kwargs["severity"] == "medium"
    assert "bank.pdf" in mock_emit.call_args.kwargs["message"]


def test_alert_pending_review_emits_medium() -> None:
    with patch("app.utils.alerting.safe_emit_s2o_event", return_value=True) as mock_emit:
        assert (
            alert_pending_review(
                session_id="s1",
                partner_id="p1",
                reason="Databricks PENDING_CLASSIFICATION_REVIEW",
            )
            is True
        )
    assert mock_emit.call_args.args[0] == "S2OPendingReview"
    assert mock_emit.call_args.kwargs["severity"] == "medium"
    assert mock_emit.call_args.kwargs["session_id"] == "s1"
    assert mock_emit.call_args.kwargs["partner_id"] == "p1"


def test_alert_db_auth_retry_emits_medium() -> None:
    with patch("app.utils.alerting.safe_emit_s2o_event", return_value=True) as mock_emit:
        assert alert_db_auth_retry(detail="retry please") is True
    assert mock_emit.call_args.args[0] == "S2ODbAuthRetry"
    assert mock_emit.call_args.kwargs["severity"] == "medium"
    assert "retry please" in mock_emit.call_args.kwargs["message"]
