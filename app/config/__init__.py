import os

SERVICE_NAME = "URL Shortener"


def get_version_string() -> str:
    return os.getenv("VERSION") or "Version Unknown"


VERSION = get_version_string()
DESCRIPTION = "URL Shortener"
HEALTH_DB_TIMEOUT_SECONDS = 3
