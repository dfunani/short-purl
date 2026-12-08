"""Unit tests for OpenAPISpecifications response model."""

from unittest.mock import patch

import pytest

from app.mapping.models.responses.openapi import OpenAPISpecifications
from app.utils.exceptions import OrchestratorServiceError


@pytest.mark.unit
class TestOpenAPISpecifications:
    def test_loads_specifications_from_file(self) -> None:
        model = OpenAPISpecifications()
        assert "info" in model.specifications

    def test_missing_file_raises_orchestrator_error(self) -> None:
        with patch("builtins.open", side_effect=FileNotFoundError("missing")):
            with pytest.raises(OrchestratorServiceError, match="OPENAPI_ERROR"):
                OpenAPISpecifications()
