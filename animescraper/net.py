"""Richieste HTTP: pagine HTML, chiamate JSON con retry e header da browser."""

from __future__ import annotations

import asyncio
import logging
import random
import re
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


class AccessDenied(Exception):
    """Il sito rifiuta le richieste da questo indirizzo IP."""


def _ip_banned(body: str) -> bool:
    """Riconosce l'errore 1006 di Cloudflare, sia in testo semplice sia in HTML."""
    return re.search(r"(?i)error\W[^0-9]{0,60}1006\b", body) is not None


def _deny_if_blocked(status: int, body: str, url: str) -> None:
    """Solleva AccessDenied se la risposta è un blocco di Cloudflare."""
    if status != httpx.codes.FORBIDDEN:
        return
    if _ip_banned(body):
        raise AccessDenied(
            f"{redact(url)}: il sito ha bloccato il tuo indirizzo IP "
            "(Cloudflare, errore 1006). Riprova più tardi.",
        )
    raise AccessDenied(f"{redact(url)}: il sito rifiuta l'accesso (HTTP 403).")


def get_html(url: str) -> tuple[str, str]:
    """Scarica una pagina e restituisce (url finale, html).

    Se il sito risponde 403 con una verifica anti-bot di Cloudflare riprova con
    cloudscraper. Se l'indirizzo IP è bloccato, o anche cloudscraper riceve 403,
    solleva AccessDenied.
    """
    time.sleep(random.uniform(0.5, 2.0))  # noqa: S311
    response = httpx.get(
        url,
        headers=browser_headers(),
        timeout=settings.PAGE_TIMEOUT,
        follow_redirects=True,
    )
    if response.status_code == httpx.codes.FORBIDDEN:
        if _ip_banned(response.text):
            _deny_if_blocked(response.status_code, response.text, url)
        log.warning("%s ha risposto 403, riprovo con cloudscraper", redact(url))
        session = cloudscraper.create_scraper(
            browser={"browser": "firefox", "platform": "darwin", "desktop": True},
        )
        fallback = session.get(url, headers=browser_headers(), timeout=settings.PAGE_TIMEOUT)
        _deny_if_blocked(fallback.status_code, fallback.text, url)
        fallback.raise_for_status()
        return fallback.url, fallback.text

    response.raise_for_status()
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
                # Pausa tra le chiamate, per non sovraccaricare il sito.
                await asyncio.sleep(random.uniform(*settings.API_PAUSE))  # noqa: S311
                try:
                    response = await self._client.get(path, params=params or None)
                    _deny_if_blocked(response.status_code, response.text, str(response.url))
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
