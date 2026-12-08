import os
from typing import Any


def get_environment_variable_safely(variable: str, secrets: dict[str, Any] | None) -> str | None:
    if secrets:
        value = secrets.get(variable)
        return str(value) if value is not None else None

    return os.environ.get(variable)


def get_environment_variable(variable: str, secrets: dict[str, Any] | None) -> str:
    if secrets:
        return str(secrets[variable])

    return os.environ[variable]


def parse_string(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned or cleaned.casefold() == "none":
        return None
    return cleaned
