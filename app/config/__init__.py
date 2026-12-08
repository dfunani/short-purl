import os

SERVICE_NAME = "FAAS S2O Orchestrator"


def get_version_string() -> str:
    return os.getenv("VERSION") or "Version Unknown"


VERSION = get_version_string()
DESCRIPTION = "FAAS S2O Orchestrator"
HEALTH_DB_TIMEOUT_SECONDS = 3
