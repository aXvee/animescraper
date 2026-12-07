"""Richieste HTTP: pagine HTML, chiamate JSON con retry e header da browser."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from urllib.parse import urlsplit

import cloudscraper
import httpx
from fake_useragent import UserAgent

from animescraper import settings

log = logging.getLogger(__name__)

_agents = UserAgent()

_BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "DNT": "1",
    "Upgrade-Insecure-Requests": "1",
}


def browser_headers(**extra: str) -> dict[str, str]:
    """Header da browser con uno user-agent Firefox casuale."""
    return {"User-Agent": str(_agents.firefox), **_BROWSER_HEADERS, **extra}


def redact(url: str) -> str:
    """URL senza query string, per non scrivere token nei log."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def get_html(url: str) -> tuple[str, str]:
    """Scarica una pagina e restituisce (url finale, html).

    Se il sito risponde 403 riprova con cloudscraper, che supera la verifica
    anti-bot di Cloudflare.
    """
    time.sleep(random.uniform(0.5, 2.0))  # noqa: S311
    try:
        response = httpx.get(
            url,
            headers=browser_headers(),
            timeout=settings.PAGE_TIMEOUT,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        if error.response.status_code != httpx.codes.FORBIDDEN:
            raise
        log.warning("%s ha risposto 403, riprovo con cloudscraper", redact(url))
        session = cloudscraper.create_scraper(
            browser={"browser": "firefox", "platform": "darwin", "desktop": True},
        )
        fallback = session.get(url, headers=browser_headers(), timeout=settings.PAGE_TIMEOUT)
        fallback.raise_for_status()
        return fallback.url, fallback.text

    return str(response.url), response.text


class JsonApi:
    """Client asincrono per le API JSON, con limite di concorrenza e retry."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers=browser_headers(Accept="application/json"),
            timeout=httpx.Timeout(settings.API_TIMEOUT, connect=10.0),
            follow_redirects=True,
        )
        self._slots = asyncio.Semaphore(settings.API_CONCURRENCY)

    async def __aenter__(self) -> JsonApi:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def get(self, path: str, **params: object) -> dict | list:
        """GET di ``path``; riprova su errori di rete, 429 e 5xx."""
        for attempt in range(1, settings.API_ATTEMPTS + 1):
            async with self._slots:
                try:
                    response = await self._client.get(path, params=params or None)
                    response.raise_for_status()
                    return response.json()
                except httpx.HTTPStatusError as error:
                    status = error.response.status_code
                    retryable = status == httpx.codes.TOO_MANY_REQUESTS or status >= 500
                    if not retryable or attempt == settings.API_ATTEMPTS:
                        log.error(
                            "GET %s fallita: HTTP %s %r",
                            path, status, error.response.text[:300],
                        )
                        raise
                    log.warning("GET %s: HTTP %s (tentativo %d)", path, status, attempt)
                except httpx.RequestError as error:
                    if attempt == settings.API_ATTEMPTS:
                        log.error("GET %s fallita: %s", path, type(error).__name__)
                        raise
                    log.warning(
                        "GET %s: %s (tentativo %d)", path, type(error).__name__, attempt,
                    )
            await asyncio.sleep(2 ** (attempt - 1) + random.uniform(0, 2))  # noqa: S311

        raise AssertionError("unreachable")
