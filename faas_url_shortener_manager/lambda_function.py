import json
from typing import Any
import boto3
import uuid
import base64
import os
import concurrent.futures
from datetime import datetime
from botocore.config import Config
from boto3.dynamodb.conditions import Key, Attr
from pydantic import BaseModel

# Configure boto3 with appropriate connection pool settings
boto_config = Config(
    max_pool_connections=50,  # Match your MAX_WORKERS value
    retries={"max_attempts": 10, "mode": "standard"},
)

# Initialize the DynamoDB client with the config
dynamodb = boto3.resource("dynamodb", region_name="eu-west-1", config=boto_config)
redirects_table = dynamodb.Table("url_redirects")

# Constants
DOMAIN = "tyme.to"
SHORT_URL_LENGTH = 6
MAX_WORKERS = 50
CHUNK_SIZE = 100
BATCH_SIZE = 1000  # Number of short URLs to generate in one batch


def generate_short_url():
    """
    Generates a unique short URL

    Returns:
        str: A random alphanumeric string
    """
    # Generate random bytes and convert to base64
    random_bytes = uuid.uuid4().bytes
    b64_string = base64.b64encode(random_bytes).decode("utf-8")

    # Remove special characters and truncate
    clean_string = "".join(c for c in b64_string if c.isalnum())
    return clean_string[:SHORT_URL_LENGTH]


def generate_batch_short_urls(count=BATCH_SIZE):
    """
    Generates a batch of potential short URLs

    Args:
        count (int): Number of short URLs to generate

    Returns:
        list: List of generated short URLs
    """
    return [generate_short_url() for _ in range(count)]


def filter_existing_short_urls(short_urls):
    """
    Filters out short URLs that already exist in DynamoDB

    Args:
        short_urls (list): List of short URLs to check

    Returns:
        list: List of unique short URLs that don't exist in the database
    """
    # DynamoDB doesn't support a direct "IN" query on primary keys,
    # so we need to use batch_get_item
    existing_urls = set()

    # Process in batches of 100 (DynamoDB limit for batch_get_item)
    for i in range(0, len(short_urls), 100):
        batch = short_urls[i : i + 100]
        keys = [{"domain": DOMAIN, "short_url": url} for url in batch]

        response = dynamodb.batch_get_item(
            RequestItems={"url_redirects": {"Keys": keys}}
        )

        if "Responses" in response and "url_redirects" in response["Responses"]:
            for item in response["Responses"]["url_redirects"]:
                existing_urls.add(item["short_url"])

    return [url for url in short_urls if url not in existing_urls]


def batch_save_url_redirects(items):
    """
    Saves multiple URL redirects to DynamoDB using batch write

    Args:
        items (list): List of (short_url, redirect_url) tuples
    """
    with redirects_table.batch_writer() as batch:
        for short_url, redirect_url in items:
            batch.put_item(
                Item={
                    "domain": DOMAIN,
                    "short_url": short_url,
                    "redirect_url": redirect_url,
                    "created_at": datetime.now().isoformat(),
                }
            )


class URL(BaseModel):
    url: str


def process_chunk(chunk: dict[uuid.UUID, URL]) -> dict[str, Any]:
    """Process a chunk of items"""
    # Get the URLs we need to shorten
    original_urls = {offer_id: data.url for offer_id, data in chunk.items()}

    # Generate 2x as many short URLs as we need to account for potential duplicates
    needed_count = len(original_urls)
    short_url_candidates = generate_batch_short_urls(needed_count * 2)

    # Filter out existing short URLs
    available_short_urls = filter_existing_short_urls(short_url_candidates)

    # Use only as many as we need
    selected_short_urls = available_short_urls[:needed_count]

    # If we don't have enough unique short URLs, generate more individually
    if len(selected_short_urls) < needed_count:
        additional_needed = needed_count - len(selected_short_urls)
        for _ in range(additional_needed):
            url = generate_short_url()
            while url in selected_short_urls:
                url = generate_short_url()
            selected_short_urls.append(url)

    # Create mapping of offer_id to short_url
    offer_to_short_url = {
        offer_id: selected_short_urls[i]
        for i, offer_id in enumerate(original_urls.keys())
    }

    # Prepare items for batch write
    items_to_save = [
        (short_url, original_urls[offer_id])
        for offer_id, short_url in offer_to_short_url.items()
    ]

    # Batch save to DynamoDB
    batch_save_url_redirects(items_to_save)

    # Prepare and return results
    results = {}
    for offer_id, short_url in offer_to_short_url.items():
        results[offer_id] = {
            "url": original_urls[offer_id],
            "short_url": f"https://{DOMAIN}/{short_url}",
        }

    return results


def chunk_dictionary(dictionary, chunk_size):
    """Split a dictionary into chunks of specified size"""
    items = list(dictionary.items())
    for i in range(0, len(items), chunk_size):
        chunk = dict(items[i : i + chunk_size])
        yield chunk


def lambda_handler(event: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """
    Main Lambda handler

    Args:
        event (dict): The Lambda event
        context (object): Lambda context

    Returns:
        dict: The processed data with short URLs
    """
    try:
        result = {}

        # Break the event into chunks
        chunks = list(chunk_dictionary(event, CHUNK_SIZE))

        # Process chunks in parallel
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_chunk = {
                executor.submit(process_chunk, chunk): i
                for i, chunk in enumerate(chunks)
            }

            for future in concurrent.futures.as_completed(future_to_chunk):
                chunk_result = future.result()
                result.update(chunk_result)

        return result

    except Exception as e:
        print(f"Error processing request: {str(e)}")
        raise
