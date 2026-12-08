"""Unit tests for bureau response models."""

import pytest

from app.mapping.types import BureauEntityType
from app.tests.conftest import (
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    build_test_bureau_response,
)


@pytest.mark.unit
class TestBureauDataResponse:
    def test_model_allows_extra_bureau_fields(self) -> None:
        response = build_test_bureau_response(
            entity_type=BureauEntityType.INDIVIDUAL,
            entity_id=TEST_ID_NUMBER,
            provider_reference="experian-123",
            features={"active_judgment_count": 0},
        )

        record = response.model_dump()

        assert record["provider_reference"] == "experian-123"
        assert record["features"] == {"active_judgment_count": 0}
        assert record["entity_id"] == TEST_ID_NUMBER
        assert "credit_check" not in record

    def test_model_includes_required_evaluation_fields(self) -> None:
        response = build_test_bureau_response(
            entity_type=BureauEntityType.COMPANY,
            entity_id=TEST_COMPANY_REG,
            ruleset_id="company_s2o_v1",
            features={"judgment_count": 0},
        )

        record = response.model_dump()

        assert {
            "id",
            "entity_type",
            "entity_id",
            "entity_details",
            "ruleset_id",
            "ruleset_version",
            "features",
            "evaluation",
        }.issubset(set(record.keys()))
