"""Riga di comando.

    python -m animescraper URL [--start N] [--end N] [--episodes 1,3,7] [--language ita]
    python -m animescraper [--language ita]   # scarica tutti gli URL in URLs.txt
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import sys
from pathlib import Path

from curl_cffi.requests.exceptions import HTTPError, RequestException
from rich.console import Console

from animescraper import __version__, settings
from animescraper.catalog import Selection, build_queue, parse_show
from animescraper.net import AccessDenied, get_html, redact
from animescraper.transfer import download_all

log = logging.getLogger("animescraper")


def episode_numbers(tokens: list[str] | None) -> frozenset[float] | None:
    """Accetta "1,3,7", "1 3 7" o un misto dei due."""
    if not tokens:
        return None
    return frozenset(
        float(int(item)) for item in ",".join(tokens).split(",") if item.strip()
    )


def output_folder(title: str, base: str | None) -> Path:
    """Cartella ``[base/]Downloads/<titolo>``, creata se manca."""
    forbidden = r'[\\/:*?"<>|]' if os.name == "nt" else r"[/:]"
    folder = Path(base or ".") / settings.OUTPUT_DIRNAME / re.sub(forbidden, "_", title)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


async def grab(url: str, wanted: Selection, base: str | None) -> None:
    """Scarica una serie a partire dall'URL della sua pagina."""
    log.info("Apro %s", url)
    final_url, html = get_html(url)
    show = parse_show(final_url, html)
    folder = output_folder(show.title, base)
    log.info("Serie %r, salvo in %s", show.title, folder)

    queue = await build_queue(show, wanted)
    log.info("%d episodi in coda", len(queue))
    download_all(show.title, queue, folder)


async def grab_queue_file(base: str | None, language: str | None) -> None:
    """Scarica ogni URL di URLs.txt, poi svuota il file."""
    urls = [
        line.strip()
        for line in settings.QUEUE_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    log.info("%d URL in %s", len(urls), settings.QUEUE_FILE)
    for position, url in enumerate(urls, start=1):
        log.info("URL %d/%d", position, len(urls))
        await grab(url, Selection(language=language), base)

    settings.QUEUE_FILE.write_text("", encoding="utf-8")
    log.info("%s svuotato", settings.QUEUE_FILE)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="animescraper",
        description="Scarica gli episodi di una serie anime.",
    )
    parser.add_argument(
        "url", nargs="?",
        help=f"pagina della serie; senza URL legge {settings.QUEUE_FILE}",
    )
    parser.add_argument("--start", type=int, help="primo episodio da scaricare")
    parser.add_argument("--end", type=int, help="ultimo episodio da scaricare")
    parser.add_argument(
        "--episodes", nargs="+",
        help="episodi specifici, es. --episodes 1,3,7 oppure --episodes 1 3 7",
    )
    parser.add_argument(
        "--language", type=str.lower, metavar="LINGUA",
        help="scarica solo i video in questa lingua (es. ita, jpn); gli episodi "
             "che non ce l'hanno vengono saltati. Predefinita: quella della pagina",
    )
    parser.add_argument(
        "--custom-path",
        help="cartella in cui creare Downloads/ (predefinita: quella corrente)",
    )
    parser.add_argument(
        "--version", action="version", version=f"animescraper {__version__}",
    )
    return parser.parse_args()


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    Console().clear()
    args = arguments()

    try:
        if args.url:
            wanted = Selection(
                numbers=episode_numbers(args.episodes), start=args.start, end=args.end,
                language=args.language,
            )
            asyncio.run(grab(args.url, wanted, args.custom_path))
        elif args.start or args.end or args.episodes:
            sys.exit("--start, --end ed --episodes richiedono un URL")
        else:
            asyncio.run(grab_queue_file(args.custom_path, args.language))
    except AccessDenied as denied:
        log.error("%s", denied)
        sys.exit(1)
    except HTTPError as error:
        log.error(
            "%s: il sito ha risposto HTTP %d",
            redact(error.response.url), error.response.status_code,
        )
        sys.exit(1)
    except RequestException as error:
        log.error("Errore di rete: %s", error)
        sys.exit(1)
