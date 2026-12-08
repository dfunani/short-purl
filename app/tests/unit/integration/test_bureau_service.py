"""Unit tests for BureauService."""

from unittest.mock import MagicMock, patch

import pytest

from app.factories.bureau import BureauFactory
from app.mapping.models.responses.bureau import BureauDataResponse
from app.mapping.types import BureauEntityType, BureauEvaluationOutcome
from app.tests.conftest import (
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    build_test_bureau_response,
)
from app.utils.exceptions import BureauServiceError


def _bureau_service(
    lambda_service: MagicMock | None = None,
    *,
    function_name: str = "faas-bureau-test",
    individual_ruleset_id: str = "individual_s2o_v1",
    company_ruleset_id: str = "company_s2o_v1",
):
    from app.integration.bureau import BureauService

    return BureauService(
        lambda_service or MagicMock(),
        function_name,
        individual_ruleset_id,
        company_ruleset_id,
    )


def _lambda_response(data: dict, status_code: int = 200) -> dict:
    return {
        "status_code": status_code,
        "message": "Credit evaluation successful",
        "data": data,
    }


@pytest.mark.unit
class TestBureauFactory:
    @patch("app.factories.bureau.app_secrets")
    def test_create_builds_function_name_from_environment(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "uat"
        mock_secrets.individual_ruleset_id = None
        mock_secrets.company_ruleset_id = None

        service = BureauFactory(MagicMock()).create()

        assert service.function_name == "faas-bureau-uat"
        assert service._get_ruleset_id(BureauEntityType.INDIVIDUAL) == "individual_s2o_v1"
        assert service._get_ruleset_id(BureauEntityType.COMPANY) == "company_s2o_v1"

    @patch("app.factories.bureau.app_secrets")
    def test_create_uses_custom_ruleset_ids_from_secrets(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_secrets.individual_ruleset_id = "custom_individual"
        mock_secrets.company_ruleset_id = "custom_company"

        service = BureauFactory(MagicMock()).create()

        assert service._get_ruleset_id(BureauEntityType.INDIVIDUAL) == "custom_individual"
        assert service._get_ruleset_id(BureauEntityType.COMPANY) == "custom_company"

    @patch("app.factories.bureau.app_secrets")
    def test_ruleset_ids_read_at_instance_creation(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_secrets.individual_ruleset_id = "first"
        mock_secrets.company_ruleset_id = "first_company"
        first = BureauFactory(MagicMock()).create()

        mock_secrets.individual_ruleset_id = "second"
        mock_secrets.company_ruleset_id = "second_company"
        second = BureauFactory(MagicMock()).create()

        assert first._ruleset_individual_id == "first"
        assert second._ruleset_individual_id == "second"
        assert first._ruleset_company_id == "first_company"
        assert second._ruleset_company_id == "second_company"


@pytest.mark.unit
class TestBureauService:
    @pytest.mark.parametrize(
        ("entity_type", "entity_id", "expected_ruleset"),
        [
            (BureauEntityType.INDIVIDUAL, TEST_ID_NUMBER, "individual_s2o_v1"),
            (BureauEntityType.COMPANY, TEST_COMPANY_REG, "company_s2o_v1"),
        ],
    )
    def test_get_mock_bureau_data_returns_pass_without_lambda(
        self,
        entity_type: BureauEntityType,
        entity_id: str,
        expected_ruleset: str,
    ) -> None:
        mock_lambda = MagicMock()
        service = _bureau_service(mock_lambda)

        result = service.get_mock_bureau_data(entity_id, entity_type)

        assert result.entity_id == entity_id
        assert result.entity_type == entity_type
        assert result.ruleset_id == expected_ruleset
        assert result.evaluation.summary.outcome == BureauEvaluationOutcome.PASS
        assert result.evaluation.summary.message == "Bureau evaluation disabled"
        mock_lambda.invoke_lambda_function_sync.assert_not_called()

    def test_get_mock_bureau_data_requires_ruleset(self) -> None:
        service = _bureau_service(individual_ruleset_id="")

        with pytest.raises(ValueError, match="Ruleset ID is required"):
            service.get_mock_bureau_data(TEST_ID_NUMBER, BureauEntityType.INDIVIDUAL)

    def test_get_bureau_evaluation_uses_unified_evaluate_credit_endpoint(self) -> None:
        mock_lambda = MagicMock()
        service = _bureau_service(mock_lambda)
        mock_lambda.invoke_lambda_function_sync.return_value = _lambda_response(
            build_test_bureau_response(entity_type=BureauEntityType.COMPANY).model_dump(mode="json")
        )

        service.get_bureau_evaluation(TEST_COMPANY_REG, BureauEntityType.COMPANY)

        payload = mock_lambda.invoke_lambda_function_sync.call_args.args[1]
        assert payload["async_function"] == "app.api.lambdas.events.evaluate_credit"

    def test_get_ruleset_id_company(self) -> None:
        service = _bureau_service(company_ruleset_id="co_rules", individual_ruleset_id="ind_rules")
        assert service._get_ruleset_id(BureauEntityType.COMPANY) == "co_rules"

    def test_get_ruleset_id_individual(self) -> None:
        service = _bureau_service(company_ruleset_id="co_rules", individual_ruleset_id="ind_rules")
        assert service._get_ruleset_id(BureauEntityType.INDIVIDUAL) == "ind_rules"

    def test_get_ruleset_id_invalid_raises(self) -> None:
        service = _bureau_service()
        with pytest.raises(BureauServiceError, match="Unsupported entity type"):
            service._get_ruleset_id(MagicMock())

    def test_get_bureau_evaluation_company(self) -> None:
        mock_lambda = MagicMock()
        bureau_payload = build_test_bureau_response(
            entity_type=BureauEntityType.COMPANY,
            entity_id=TEST_COMPANY_REG,
            ruleset_id="company_ruleset",
        )
        mock_lambda.invoke_lambda_function_sync.return_value = _lambda_response(bureau_payload.model_dump(mode="json"))
        service = _bureau_service(mock_lambda, company_ruleset_id="company_ruleset")

        result = service.get_bureau_evaluation(TEST_COMPANY_REG, BureauEntityType.COMPANY)

        assert isinstance(result, BureauDataResponse)
        assert result.entity_id == TEST_COMPANY_REG
        mock_lambda.invoke_lambda_function_sync.assert_called_once()
        function_name, payload = mock_lambda.invoke_lambda_function_sync.call_args.args
        assert function_name == "faas-bureau-test"
        assert payload["async_function"] == "app.api.lambdas.events.evaluate_credit"
        assert payload["params"] == {
            "entity_id": TEST_COMPANY_REG,
            "entity_type": "company",
            "force": False,
            "ruleset_id": "company_ruleset",
        }

    def test_get_bureau_evaluation_individual(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = _lambda_response(
            build_test_bureau_response(
                entity_type=BureauEntityType.INDIVIDUAL,
                ruleset_id="individual_ruleset",
            ).model_dump(mode="json")
        )
        service = _bureau_service(mock_lambda, individual_ruleset_id="individual_ruleset")

        result = service.get_bureau_evaluation(TEST_ID_NUMBER, BureauEntityType.INDIVIDUAL)

        assert isinstance(result, BureauDataResponse)
        payload = mock_lambda.invoke_lambda_function_sync.call_args.args[1]
        assert payload["async_function"] == "app.api.lambdas.events.evaluate_credit"
        assert payload["params"]["ruleset_id"] == "individual_ruleset"
        assert payload["params"]["entity_id"] == TEST_ID_NUMBER
        assert payload["params"]["entity_type"] == "individual"

    def test_get_bureau_evaluation_rejects_failed_lambda_response(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "status_code": 500,
            "message": "Internal server error - company",
            "data": "Experian unavailable",
        }
        service = _bureau_service(mock_lambda)

        with pytest.raises(BureauServiceError, match="Experian unavailable"):
            service.get_bureau_evaluation(TEST_COMPANY_REG, BureauEntityType.COMPANY)

    def test_get_bureau_evaluation_rejects_non_object_success_data(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "status_code": 200,
            "message": "Credit evaluation successful - company",
            "data": "unexpected",
        }
        service = _bureau_service(mock_lambda)

        with pytest.raises(BureauServiceError, match="invalid data"):
            service.get_bureau_evaluation(TEST_COMPANY_REG, BureauEntityType.COMPANY)
