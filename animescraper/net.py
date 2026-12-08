"""Richieste HTTP con l'impronta di un browser vero (curl_cffi), con retry.

Cloudflare non guarda solo lo user-agent: riconosce anche come il client apre
la connessione TLS/HTTP2. curl_cffi la apre come Firefox o Chrome, e così
il cookie ``cf_clearance`` preso dal browser resta valido anche qui.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from http import HTTPStatus
from urllib.parse import urlsplit

from curl_cffi import CurlOpt
from curl_cffi import requests as curl
from curl_cffi.requests.exceptions import HTTPError, RequestException

from animescraper import settings

log = logging.getLogger(__name__)

# Il browser da imitare deve essere lo stesso dello user-agent, altrimenti
# impronta TLS e user-agent si contraddicono.
_ua = settings.USER_AGENT or ""
IMPERSONATE = "chrome" if "Chrome/" in _ua and "Firefox/" not in _ua else "firefox"

# Opzioni curl per le richieste al sito: con ANIMESCRAPER_IP si forza IPv4 o
# IPv6 (CURL_IPRESOLVE_V4 = 1, CURL_IPRESOLVE_V6 = 2). I download dei video non
# le usano: vanno ad altri server, che potrebbero non avere IPv6.
SITE_CURL_OPTIONS = (
    {CurlOpt.IPRESOLVE: 2 if settings.IP_VERSION == "6" else 1}
    if settings.IP_VERSION else {}
)


def browser_headers(*, site: bool = False, **extra: str) -> dict[str, str]:
    """Header da aggiungere a quelli che curl_cffi manda già come il browser.

    Senza ``ANIMESCRAPER_USER_AGENT`` lo user-agent è quello di
    ``IMPERSONATE``. Il cookie va solo al sito (``site=True``), mai ai server
    da cui si scaricano i video.
    """
    headers = {"Accept-Language": "it-IT,it;q=0.9,en;q=0.8", **extra}
    if settings.USER_AGENT:
        headers["User-Agent"] = settings.USER_AGENT
    if site and settings.COOKIE:
        headers["Cookie"] = settings.COOKIE
    return headers


def redact(url: str) -> str:
    """URL senza query string, per non scrivere token nei log."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


class AccessDenied(Exception):
    """Il sito rifiuta le richieste da questo indirizzo IP."""


def _ip_banned(body: str) -> bool:
    """Riconosce l'errore 1006 di Cloudflare, sia in testo semplice sia in HTML."""
    return re.search(r"(?i)error\W[^0-9]{0,60}1006\b", body) is not None


def _challenge(response: curl.Response) -> bool:
    """La risposta è la pagina di verifica di Cloudflare ("Just a moment...")."""
    return (
        response.headers.get("cf-mitigated") == "challenge"
        or ("challenge-platform" in response.text and "Just a moment" in response.text)
    )


def _block_details(response: curl.Response) -> str:
    """IP visto da Cloudflare, Ray ID e identità inviata, per diagnostica."""
    body = response.text
    ip = re.search(r'id="cf-footer-ip"[^>]*>\s*([^<\s]+)', body)
    ray = response.headers.get("cf-ray") or (
        match.group(1) if (match := re.search(r"Ray ID:\s*(?:<[^>]+>)?\s*([0-9a-f]+)", body))
        else None
    )
    return (
        f"\n  IP visto dal sito: {ip.group(1) if ip else 'non indicato'}"
        f"\n  Cloudflare Ray ID: {ray or 'non indicato'}"
        f"\n  Browser imitato: {IMPERSONATE}"
        f"\n  User-Agent: {settings.USER_AGENT or 'quello di ' + IMPERSONATE}"
        f"\n  Cookie: {'impostato' if settings.COOKIE else 'non impostato'}"
        f"\n  ANIMESCRAPER_IP: {settings.IP_VERSION or 'non impostato (IPv4 o IPv6, sceglie il sistema)'}"
    )


def _rate_limited(response: curl.Response) -> bool:
    """Errore 1015 di Cloudflare: troppe richieste in poco tempo."""
    return (
        response.status_code == HTTPStatus.TOO_MANY_REQUESTS
        and re.search(r"(?i)error\W[^0-9]{0,60}1015\b", response.text) is not None
    )


def _deny_if_blocked(response: curl.Response, url: str) -> None:
    """Solleva AccessDenied se la risposta è un blocco di Cloudflare."""
    if _rate_limited(response):
        raise AccessDenied(
            f"{redact(url)}: Cloudflare ha limitato le richieste (errore 1015, troppe "
            "richieste in poco tempo). Aspetta almeno qualche minuto prima di riprovare: "
            "insistere allunga il blocco." + _block_details(response),
        )
    if response.status_code != HTTPStatus.FORBIDDEN and not _challenge(response):
        return
    if _ip_banned(response.text):
        reason = "il sito ha bloccato il tuo indirizzo IP (Cloudflare, errore 1006). Riprova più tardi."
    elif _challenge(response) and not settings.COOKIE:
        reason = (
            "Cloudflare chiede la verifica del browser. Imposta ANIMESCRAPER_COOKIE e "
            "ANIMESCRAPER_USER_AGENT con i valori del tuo browser (vedi README)."
        )
    elif _challenge(response):
        reason = (
            "Cloudflare chiede di nuovo la verifica: il cookie è scaduto, oppure "
            "user-agent o IP non sono quelli del browser da cui l'hai copiato."
        )
    else:
        reason = "il sito rifiuta l'accesso (HTTP 403)."
    raise AccessDenied(f"{redact(url)}: {reason}" + _block_details(response))


def get_html(url: str) -> tuple[str, str]:
    """Scarica una pagina e restituisce (url finale, html).

    Se Cloudflare blocca la richiesta solleva AccessDenied.
    """
    time.sleep(random.uniform(0.5, 2.0))  # noqa: S311
    response = curl.get(
        url,
        impersonate=IMPERSONATE,
        headers=browser_headers(site=True),
        timeout=settings.PAGE_TIMEOUT,
        curl_options=SITE_CURL_OPTIONS,
    )
    log.info("GET %s: HTTP %d", redact(url), response.status_code)
    _deny_if_blocked(response, url)
    response.raise_for_status()
    return response.url, response.text


def _retry_after(response: curl.Response, attempt: int) -> float:
    """Attesa dopo un 429: quella chiesta dal sito, altrimenti 30 s per tentativo."""
    header = response.headers.get("Retry-After") or ""
    wanted = float(header) if header.isdigit() else 30.0 * attempt
    log.warning("Il sito chiede di rallentare: attendo %.0f secondi", wanted)
    return wanted


class JsonApi:
    """Client asincrono per le API JSON, con limite di concorrenza e retry."""

    def __init__(self, base_url: str) -> None:
        self._client = curl.AsyncSession(
            base_url=base_url,
            impersonate=IMPERSONATE,
            headers=browser_headers(site=True, Accept="application/json"),
            timeout=(10.0, settings.API_TIMEOUT),
            curl_options=SITE_CURL_OPTIONS,
        )
        self._slots = asyncio.Semaphore(settings.API_CONCURRENCY)

    async def __aenter__(self) -> JsonApi:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.close()

    async def get(self, path: str, **params: object) -> dict | list:
        """GET di ``path``; riprova su errori di rete, 429 e 5xx."""
        for attempt in range(1, settings.API_ATTEMPTS + 1):
            async with self._slots:
                # Pausa tra le chiamate, per non sovraccaricare il sito.
                await asyncio.sleep(random.uniform(*settings.API_PAUSE))  # noqa: S311
                try:
                    response = await self._client.get(path, params=params or None)
                    _deny_if_blocked(response, response.url)
                    response.raise_for_status()
                    return response.json()
                except HTTPError as error:
                    status = error.response.status_code
                    retryable = status == HTTPStatus.TOO_MANY_REQUESTS or status >= 500
                    if not retryable or attempt == settings.API_ATTEMPTS:
                        log.error(
                            "GET %s fallita: HTTP %s %r",
                            path, status, error.response.text[:300],
                        )
                        raise
                    log.warning("GET %s: HTTP %s (tentativo %d)", path, status, attempt)
                    if status == HTTPStatus.TOO_MANY_REQUESTS:
                        await asyncio.sleep(_retry_after(error.response, attempt))
                except RequestException as error:
                    if attempt == settings.API_ATTEMPTS:
                        log.error("GET %s fallita: %s", path, type(error).__name__)
                        raise
                    log.warning(
                        "GET %s: %s (tentativo %d)", path, type(error).__name__, attempt,
                    )
            await asyncio.sleep(2 ** (attempt - 1) + random.uniform(0, 2))  # noqa: S311

        raise AssertionError("unreachable")
