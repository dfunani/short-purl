"""Test configuration and shared fixtures for FAAS S2O Orchestrator tests.

``app.config.secrets`` runs ``init_secrets()`` at import time, reading its
configuration from environment variables. Tests must therefore populate the
environment from ``test.env`` *before* importing ``app``. This bootstrap lives
here (the first conftest pytest loads for ``testpaths = app/tests``) so nothing
test-related needs to leak into the project root.

The service now uses SQLAlchemy directly (no Flask / Flask-SQLAlchemy / Flask-
Migrate). Unit API tests mock the service layer, so the ``client`` fixture spins
up the FastAPI app without touching a database. Integration tests use the real
SQLAlchemy ``engine``/``SessionLocal`` and are skipped automatically when no
PostgreSQL instance is reachable.
"""

import os
import random
from collections.abc import Callable, Generator
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# ``app/tests/conftest.py`` -> parents[2] is the project root holding ``test.env``.
_TEST_ENV_FILE = Path(__file__).resolve().parents[2] / "test.env"


def _bootstrap_test_env() -> None:
    """Load ``test.env`` into ``os.environ`` before ``app`` is imported.

    Real environment variables always take precedence (``setdefault``), so CI
    overrides remain effective and the file is only a local fallback.
    """
    if _TEST_ENV_FILE.exists():
        for raw_line in _TEST_ENV_FILE.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    os.environ.setdefault("TESTING", "true")
    os.environ.setdefault("pipeline", "true")


_bootstrap_test_env()

from app import create_app  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402

# Model modules must be imported so ``Base.metadata`` is complete before the
# integration fixtures create/drop tables (``messages`` has an FK to ``sessions``,
# so a partial metadata breaks the drop order).
from app.mapping.models.responses.bureau import (  # noqa: E402
    BureauDataResponse,
    Evaluation,
    Summary,
)  # noqa: E402
from app.mapping.models.responses.sessions import SessionResponse  # noqa: E402
from app.mapping.types import BureauEntityType, BureauEvaluationOutcome  # noqa: E402
from app.utils.database import ensure_postgresql_schemas  # noqa: E402


@pytest.fixture(scope="session")
def mock_secrets() -> Mock:
    """Mock secrets for testing."""
    secrets = Mock()
    secrets.db_host = "localhost"
    secrets.db_name = "faass2oorchestrator"
    secrets.db_port = "5432"
    secrets.db_username = "faasuser"
    secrets.db_password = "faaspassword"
    secrets.doc2data_api_url = "https://test.example.com/doc2data"
    secrets.orchestrator_api_url = "https://test.example.com/orchestrator"
    secrets.token = "test_token"  # nosec B105
    secrets.environment = "test"
    secrets.databricks_host = "https://api.databricks.com"
    secrets.databricks_client_id = "random-test-string"
    secrets.databricks_client_secret = "random-test-string"  # nosec B105
    secrets.databricks_job_id = "random-test-string"
    secrets.databricks_scope = "all-apis"
    secrets.databricks_grant_type = "client_credentials"
    secrets.databricks_job_run_endpoint = "/api/2.1/jobs/run-now"
    secrets.databricks_token_endpoint = "/oidc/v1/token"  # nosec B105
    secrets.otp_service_url = "https://test.example.com/otp"
    secrets.otp_verified_ttl_minutes = 1440
    secrets.is_otp_enabled = True
    secrets.is_communications_enabled = True
    secrets.is_v2_enabled = True
    secrets.messages_batch_size = 10
    secrets.offer_link_base_url = "https://www.google.com"
    secrets.messenger_api_url = "http://messenger:8000/messenger"
    secrets.communication_templates = {
        "offer_approved": "HX_APPROVED",
        "offer_declined": "HX_DECLINED",
        "pending_review": "HX_REVIEW",
        "offer_subject_to_financial_data": "HX_SUBJECT_TO_FINANCIAL_DATA",
        "offer_subject_to_underwriting": "HX_SUBJECT_TO_UNDERWRITING",
    }
    return secrets


def _database_available() -> bool:
    """Return True when the configured PostgreSQL ``engine`` accepts connections."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


@pytest.fixture(scope="session")
def test_database() -> Generator[None]:
    """Create the schema/tables for integration tests against the real test DB.

    Integration tests run against a real PostgreSQL instance (spun up via
    ``docker-compose.test.yml``). A missing/unreachable database is a hard
    failure (``assert``) rather than a skip, so we never get a false-green run.
    Alembic migrations are the source of truth in deploy; for tests we create the
    tables directly from ``Base.metadata`` against the configured engine.
    """
    assert (
        _database_available()
    ), "Integration tests require a reachable PostgreSQL test database"

    ensure_postgresql_schemas(engine, Base.metadata)
    Base.metadata.create_all(bind=engine)
    try:
        yield
    finally:
        Base.metadata.drop_all(bind=engine)


def _truncate_all_tables() -> None:
    """Delete all rows so each integration test starts from a clean slate.

    The serialiser/services open their own ``SessionLocal`` sessions and commit,
    so isolation is achieved by post-test cleanup rather than a wrapping
    transaction.
    """
    with SessionLocal() as cleanup:
        for table in reversed(Base.metadata.sorted_tables):
            cleanup.execute(table.delete())
        cleanup.commit()


@pytest.fixture
def db_session(test_database: None) -> Generator[Session]:
    """Provide a real SQLAlchemy session for integration tests; clean up after."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        _truncate_all_tables()


@pytest.fixture
def test_db(test_database: None) -> Generator[Session]:
    """Integration test fixture exposing a real SQLAlchemy session.

    Rows created during the test (including those committed by the serialiser via
    its own sessions) are removed afterwards to isolate tests.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        _truncate_all_tables()


@pytest.fixture
def app() -> FastAPI:
    """The FastAPI application under test (one instance per test)."""
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Generator[TestClient]:
    """FastAPI test client.

    Unit API tests mock the service layer, so the app never touches a database
    and no PostgreSQL instance is required.
    """
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def override_service(
    app: FastAPI,
) -> Generator[Callable[[Callable[..., Any], Any], Any]]:
    """Override a FastAPI service dependency with a mock.

    Services are wired through ``app.services.factories`` and injected via
    ``Depends(...)``, so unit API tests swap the *factory* dependency rather than
    patching the service class. Overrides are scoped to the per-test app and
    cleared afterwards.
    """

    def _override(dependency: Callable[..., Any], mock: Any) -> Any:
        app.dependency_overrides[dependency] = lambda: mock
        return mock

    yield _override
    app.dependency_overrides.clear()


@pytest.fixture
def random_provider_name() -> str:
    return random.choice(["spike", "truid"])


TEST_CELLPHONE = "+27821234567"
TEST_ID_NUMBER = "9001015800088"
TEST_COMPANY_REG = "2020/123456/07"
TEST_SALESFORCE_APPLICATION_ID = "a0X000000SalesforceApp"
TEST_SALESFORCE_MERCHANT_ID = "RC-1234567"


def build_test_session_response(**overrides: Any) -> SessionResponse:
    """Build a valid SessionResponse for unit tests."""

    from app.mapping.models.responses.sessions import SessionResponse
    from app.mapping.types import SessionStatus, SessionType

    defaults: dict[str, Any] = {
        "session_id": (
            uuid4() if "session_id" not in overrides else overrides["session_id"]
        ),
        "partner_id": (
            uuid4() if "partner_id" not in overrides else overrides["partner_id"]
        ),
        "merchant_id": "+27821234567",
        "application_id": TEST_CELLPHONE,
        "session_type": SessionType.FAAS.value,
        "status": SessionStatus.CREATED.value,
        "uploads": 0,
        "responses": 0,
        "data": {"uploads": [], "responses": []},
        "decision": None,
        "offer": None,
        "merchant": None,
        "bureau": None,
        "pre_existing_records": None,
        # Default to a session that has passed OTP; tests for the OTP guard set otp=False.
        "otp": True,
        "otp_channel": None,
        "consent": False,
        "created_at": datetime.now(),
        "updated_at": datetime.now(),
    }
    defaults.update(overrides)
    # Keep otp_data in sync with otp=True so TTL checks in require_otp_verified pass.
    if defaults.get("otp") and not defaults.get("otp_data"):
        defaults["otp_data"] = {"verified_at": datetime.now().isoformat()}
    return SessionResponse(**defaults)


def build_v1_salesforce_session_response(**overrides: Any) -> SessionResponse:
    """Build a SessionResponse for v1 Salesforce journey tests."""
    from app.mapping.types import SessionType

    return build_test_session_response(
        application_id=TEST_SALESFORCE_APPLICATION_ID,
        merchant_id=TEST_SALESFORCE_MERCHANT_ID,
        session_type=SessionType.SALESFORCE.value,
        **overrides,
    )


def build_v2_session_response(**overrides: Any) -> SessionResponse:
    """Build a SessionResponse for v2 FAAS journey tests."""
    from app.mapping.types import SessionType

    defaults: dict[str, Any] = {
        "application_id": TEST_CELLPHONE,
        "merchant_id": None,
        "session_type": SessionType.FAAS.value,
    }
    defaults.update(overrides)
    return build_test_session_response(**defaults)


def build_test_bureau_response(**overrides: Any) -> BureauDataResponse:
    """Build a valid BureauDataResponse for unit tests."""

    bureau_id = overrides.pop("id", uuid4())
    defaults: dict[str, Any] = {
        "id": bureau_id,
        "entity_type": BureauEntityType.INDIVIDUAL,
        "entity_id": TEST_ID_NUMBER,
        "entity_details": {"name": {"first_name": "Test", "last_name": "User"}},
        "ruleset_id": "individual_s2o_v1",
        "ruleset_version": "1.0.0",
        "features": {"compuscore": 642},
        "evaluation": Evaluation(
            rules={},
            summary=Summary(
                outcome=BureauEvaluationOutcome.PASS,
                message="ok",
                failed_rules=[],
                refer_rules=[],
            ),
        ),
    }
    defaults.update(overrides)
    return BureauDataResponse(**defaults)
