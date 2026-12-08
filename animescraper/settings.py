"""Valori di configurazione condivisi."""

import os
import re
from pathlib import Path

OUTPUT_DIRNAME = "Downloads"
QUEUE_FILE = Path("URLs.txt")


def _pause(raw: str) -> tuple[float, float]:
    """Legge ANIMESCRAPER_PAUSE: "3" (secondi fissi) o "2-4" (casuale tra 2 e 4)."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:-\s*(\d+(?:\.\d+)?)\s*)?", raw)
    if not match:
        raise SystemExit(
            f"ANIMESCRAPER_PAUSE={raw!r} non valido: usa i secondi, es. 3 oppure 2-4",
        )
    low = float(match.group(1))
    high = float(match.group(2) or low)
    if low > high:
        raise SystemExit(f"ANIMESCRAPER_PAUSE={raw!r}: il minimo supera il massimo")
    return low, high


# Una chiamata API alla volta, con una pausa casuale prima di ognuna (secondi,
# da ANIMESCRAPER_PAUSE): con 2-4 sono circa 20 chiamate al minuto, per non
# farsi limitare o bannare da Cloudflare.
API_CONCURRENCY = 1
API_PAUSE = _pause(os.environ.get("ANIMESCRAPER_PAUSE") or "2-4")
PARALLEL_DOWNLOADS = 2

API_ATTEMPTS = 4
DOWNLOAD_ATTEMPTS = 4

PAGE_TIMEOUT = 10.0  # durata massima della richiesta di una pagina
API_TIMEOUT = 60.0
STREAM_TIMEOUT = 10.0  # nei download: secondi senza ricevere dati prima di arrendersi

CHUNK_SIZE = 1024 * 1024

# Identità del browser, copiata dal tuo browser per superare Cloudflare (vedi
# README). Lo user-agent deve essere esattamente quello del browser da cui
# viene il cookie. Senza user-agent si usa quello del browser imitato.
USER_AGENT = os.environ.get("ANIMESCRAPER_USER_AGENT", "").strip() or None


def _cookie(raw: str) -> str | None:
    """Accetta l'header Cookie intero ("a=1; b=2") o solo il valore di cf_clearance."""
    raw = raw.strip()
    if not raw:
        return None
    return raw if "=" in raw.split(";")[0] else f"cf_clearance={raw}"


COOKIE = _cookie(os.environ.get("ANIMESCRAPER_COOKIE", ""))

# Versione di IP per le richieste al sito: "6", "4" o vuoto (sceglie il sistema).
# Il cookie vale solo dall'IP del browser: se il browser esce in IPv6 serve "6",
# altrimenti a volte la connessione parte in IPv4 con un altro indirizzo.
IP_VERSION = os.environ.get("ANIMESCRAPER_IP", "").strip() or None
if IP_VERSION not in (None, "4", "6"):
    raise SystemExit(f"ANIMESCRAPER_IP={IP_VERSION!r} non valido: usa 4, 6 o lascialo vuoto")
