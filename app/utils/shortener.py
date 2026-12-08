from typing import Any


def chunk_urls(
    urls: list[dict[str, Any]], chunk_size: int = 100
) -> list[list[dict[str, Any]]]:
    """Chunk a list of URLs into a list of lists of URLs."""
    return [urls[i : i + chunk_size] for i in range(0, len(urls), chunk_size)]
