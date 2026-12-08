"""Unit tests for swagger helpers."""

import pytest
from fastapi import FastAPI

from app.utils.swagger import override_openapi_schema, read_swagger_specification


@pytest.mark.unit
class TestSwaggerHelpers:
    def test_read_swagger_specification_strips_security(self, tmp_path) -> None:
        spec_file = tmp_path / "swagger.yaml"
        spec_file.write_text(
            "info:\n  title: Test\npaths:\n  /health:\n    get:\n      security:\n        - bearer: []\n"
        )

        spec = read_swagger_specification(str(spec_file))

        assert spec["info"]["title"] == "Test"
        assert "security" not in spec["paths"]["/health"]["get"]

    def test_override_openapi_schema_caches_specification(self) -> None:
        app = FastAPI()
        specification = {"info": {"title": "Cached"}, "paths": {}}
        override_openapi_schema(app, specification)

        assert app.openapi() == specification
        assert app.openapi() is app.openapi_schema
