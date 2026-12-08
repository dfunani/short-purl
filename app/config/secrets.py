import threading
import time

from app.integration.aws.secrets import Secrets, SecretsHandler
from app.utils import logger
from app.utils.helpers import get_environment_variable_safely

_REFRESH_MIN_INTERVAL_SECONDS = 5.0

_refresh_lock = threading.Lock()
_last_refresh_monotonic: float | None = None


def init_secrets() -> Secrets:
    logger.info("Secret initialization")

    secret_arn = get_environment_variable_safely("project_environment_variables", None)
    logger.info("Secrets ARN configured", configured=bool(secret_arn))

    secret_handler = SecretsHandler(secret_arn if secret_arn else "")
    secrets = secret_handler.secrets

    logger.info("Secrets loaded", environment=secrets.environment)
    return secrets


def refresh_app_secrets() -> Secrets:
    """Re-fetch secrets from AWS Secrets Manager and update ``app_secrets`` in-place.

    Calls within ``_REFRESH_MIN_INTERVAL_SECONDS`` of the previous successful
    refresh are coalesced and return the existing ``app_secrets`` unchanged."""
    global app_secrets, _last_refresh_monotonic

    with _refresh_lock:
        now = time.monotonic()
        if _last_refresh_monotonic is not None and now - _last_refresh_monotonic < _REFRESH_MIN_INTERVAL_SECONDS:
            logger.debug(f"Skipping secrets refresh; last refresh was {now - _last_refresh_monotonic:.2f}s ago")
            return app_secrets

        logger.info("Refreshing secrets from Secrets Manager")
        new_secrets = init_secrets()
        for key, value in new_secrets.model_dump().items():
            setattr(app_secrets, key, value)
        _last_refresh_monotonic = time.monotonic()
        return app_secrets


global app_secrets
app_secrets = init_secrets()
