"""Secrets model — communication_templates keys must match MessageTemplate."""

import json

import pytest
from pydantic import ValidationError

from app.mapping.models.secrets import Secrets
from app.mapping.types import MessageTemplate

UAT_COMMUNICATION_TEMPLATES_JSON = (
    '{"offer_approved": "HX718c31fc466865e717b1c8fc1ae262bd", '
    '"offer_declined": "HXa6290bafc7163f7ceda576809da9850a", '
    '"pending_review": "HX74bac1993b8b4b7d7e4e5bb7648d6003", '
    '"session_failed": "HX74bac1993b8b4b7d7e4e5bb7648d6003", '
    '"offer_subject_to_financial_data": "HXa321502f8a751581be1670e980311b1a", '
    '"offer_subject_to_underwriting": "HX892e4f909f817e8d134d7d8783b1bfc5" }'
)


def _base_secrets(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "db_host": "db",
        "db_name": "faas",
        "db_port": "5432",
        "db_username": "user",
        "db_password": "pass",
        "token": "token",
        "environment": "uat",
        "doc2data_api_url": "http://d2d",
        "orchestrator_api_url": "http://orch",
        "bureau_api_url": "http://bureau",
        "crm_api_url": "http://crm",
        "offer_api_url": "http://offer",
        "otp_service_url": "http://otp",
        "databricks_host": "https://dbx",
        "databricks_client_id": "id",
        "databricks_client_secret": "secret",
        "databricks_scope": "all",
        "databricks_token_endpoint": "/token",
        "databricks_grant_type": "client_credentials",
        "databricks_job_id": "1",
        "databricks_job_run_endpoint": "/run",
        "offer_link_base_url": "https://offer.link",
        "communication_templates": {},
    }
    payload.update(overrides)
    return payload


def test_uat_communication_templates_json_validates() -> None:
    secrets = Secrets.model_validate(
        _base_secrets(communication_templates=json.loads(UAT_COMMUNICATION_TEMPLATES_JSON))
    )

    assert secrets.communication_templates[MessageTemplate.OFFER_APPROVED] == "HX718c31fc466865e717b1c8fc1ae262bd"
    assert secrets.communication_templates[MessageTemplate.OFFER_DECLINED] == "HXa6290bafc7163f7ceda576809da9850a"
    assert secrets.communication_templates[MessageTemplate.PENDING_REVIEW] == "HX74bac1993b8b4b7d7e4e5bb7648d6003"
    assert secrets.communication_templates[MessageTemplate.SESSION_FAILED] == "HX74bac1993b8b4b7d7e4e5bb7648d6003"
    assert (
        secrets.communication_templates[MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA]
        == "HXa321502f8a751581be1670e980311b1a"
    )
    assert (
        secrets.communication_templates[MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING]
        == "HX892e4f909f817e8d134d7d8783b1bfc5"
    )


def test_unknown_communication_template_key_fails_validation() -> None:
    with pytest.raises(ValidationError):
        Secrets.model_validate(_base_secrets(communication_templates={"not_a_template": "HX_UNKNOWN"}))
