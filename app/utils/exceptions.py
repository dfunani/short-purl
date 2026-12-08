from fastapi import status


class URLShortenerServiceError(Exception):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR


class SessionServiceError(URLShortenerServiceError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR


class SessionNotFoundError(URLShortenerServiceError):
    status_code = status.HTTP_404_NOT_FOUND


class SecretsManagerError(URLShortenerServiceError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR


class DependencyError(URLShortenerServiceError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
