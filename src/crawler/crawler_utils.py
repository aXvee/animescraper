"""Crawler module of the project.

Module that provides functions to retrieve, extract, and process anime episode video
URLs from a web page.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import sys
from asyncio import Semaphore
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import httpx

from src.config import (
    BASE_HEADERS,
    DOWNLOAD_LINK_PATTERN,
    prepare_headers,
)

if TYPE_CHECKING:
    from bs4 import Tag


def validate_url(url: str) -> str:
    """Validate a URL by ensuring it does not have a trailing slash."""
    if url.endswith("/"):
        return url.rstrip("/")
    return url


def extract_host_domain(url: str) -> str:
    """Extract the host/domain name from a given URL."""
    parsed_url = urlparse(url)
    return parsed_url.netloc


def _safe_request_url(url: str) -> str:
    """Return a request URL without credentials, query parameters, or fragments."""
    parsed_url = urlparse(url)
    host = parsed_url.hostname or "<unknown>"
    if ":" in host:
        host = f"[{host}]"
    port = f":{parsed_url.port}" if parsed_url.port else ""
    return f"{parsed_url.scheme}://{host}{port}{parsed_url.path}"


def extract_name_from_title_tag(title_tag: Tag) -> str:
    """Extract the anime name from the title tag."""
    title_text = title_tag.string

    # Extract anime name from AnimeUnity title format
    if "AnimeUnity ~" in title_text:
        return title_text.split("AnimeUnity ~")[1].split("Streaming")[0].strip()

    # Fallback: Just use the title with cleanup
    return title_text.replace("AnimeUnity", "").replace("~", "").strip()


def validate_episode_range(
    start_episode: int | None,
    end_episode: int | None,
    num_episodes: int,
) -> None:
    """Validate the episode range to ensure it is within acceptable bounds."""

    def log_and_exit(message: str) -> None:
        logging.error(message)
        sys.exit(1)

    if start_episode and (start_episode < 1 or start_episode > num_episodes):
        log_and_exit(f"Start episode must be between 1 and {num_episodes}.")

    if start_episode and end_episode:
        if start_episode > end_episode:
            log_and_exit("Start episode cannot be greater than end episode.")

        if end_episode > num_episodes:
            log_and_exit(f"End episode must be between 1 and {num_episodes}.")


def episode_in_range(num: str, start: int | None, end: int | None) -> bool:
    """Check if episode number is within the specified range.

    The range is intended to be inclusive. If the episode number cannot be compared as
    a float, it is included by default. This assumes that the range is primarily used to
    exclude episodes, so the fallback behavior is to include everything unless
    explicitly excluded.
    """
    try:
        n = float(num)

    except ValueError:
        return True

    return (n >= start if start is not None else True) and (
        n <= end if end is not None else True
    )


async def fetch_with_retries(
    url: str,
    semaphore: Semaphore,
    headers: dict | None = None,
    params: dict | None = None,
    retries: int = 4,
) -> httpx.Response:
    """Fetch data from a URL with retries on failure."""
    if retries < 1:
        raise ValueError("retries must be at least 1")

    # Use better headers if none provided
    if headers is None:
        headers = prepare_headers()
        headers.update(BASE_HEADERS)

    # First try with httpx
    async with semaphore, httpx.AsyncClient(
        headers=headers,
        timeout=httpx.Timeout(60.0, connect=10.0),
        follow_redirects=True,
    ) as client:
        for attempt in range(retries):
            try:
                response = await client.get(url, params=params)
                response.raise_for_status()
                return response

            except httpx.HTTPStatusError as https_err:
                status_code = https_err.response.status_code
                safe_url = _safe_request_url(str(https_err.response.url))
                body_preview = " ".join(https_err.response.text.split())[:300]
                if status_code != 429 and status_code < 500:
                    logging.error(
                        "Request to %s was rejected: HTTP %s "
                        "(content-type=%s, body=%r)",
                        safe_url,
                        status_code,
                        https_err.response.headers.get("content-type", "unknown"),
                        body_preview,
                    )
                    raise
                if attempt == retries - 1:
                    logging.error(
                        "Request to %s failed after %s attempts: HTTP %s "
                        "(content-type=%s, body=%r)",
                        safe_url,
                        retries,
                        status_code,
                        https_err.response.headers.get("content-type", "unknown"),
                        body_preview,
                    )
                    raise
                logging.warning(
                    "HTTP %s from %s on attempt %s/%s (content-type=%s, body=%r)",
                    status_code,
                    safe_url,
                    attempt + 1,
                    retries,
                    https_err.response.headers.get("content-type", "unknown"),
                    body_preview,
                )

            except httpx.RequestError as request_err:
                safe_url = _safe_request_url(url)
                cause = request_err.__cause__
                cause_detail = "no underlying cause"
                if cause is not None:
                    cause_detail = f"{type(cause).__name__}: {cause}"
                if attempt == retries - 1:
                    detail = str(request_err)
                    if request_err.request is not None:
                        detail = detail.replace(str(request_err.request.url), safe_url)
                    logging.error(
                        "Request to %s failed after %s attempts: %s (%s)",
                        safe_url,
                        retries,
                        detail or type(request_err).__name__,
                        cause_detail,
                    )
                    raise
                logging.warning(
                    "Request to %s failed on attempt %s/%s: %s (%s)",
                    safe_url,
                    attempt + 1,
                    retries,
                    type(request_err).__name__,
                    cause_detail,
                )

            delay = 2**attempt + random.uniform(0, 2)  # noqa: S311
            await asyncio.sleep(delay)

    raise RuntimeError("Request retry loop exited unexpectedly")


def extract_download_link(script_items: list, video_url: str) -> str | None:
    """Extract the download URL from a list of script items."""
    logging.debug("Searching %d script elements for a download link", len(script_items))
    for item in script_items:
        match = re.search(DOWNLOAD_LINK_PATTERN, item.text)
        if match:
            return match.group(1)

    # Return None if no download link is found
    logging.error("Could not extract a download link from video page %s", video_url)
    return None
