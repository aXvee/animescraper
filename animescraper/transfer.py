"""Download dei file video con retry e barre di avanzamento."""

from __future__ import annotations

import logging
import random
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from curl_cffi import requests as curl
from curl_cffi.requests.exceptions import RequestException
from rich.live import Live
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeRemainingColumn,
)

from animescraper import settings
from animescraper.net import IMPERSONATE, browser_headers, redact

log = logging.getLogger(__name__)


def file_name_for(response: curl.Response, label: str) -> str:
    """Nome del file: dal parametro ``filename`` dell'URL finale, se presente."""
    names = parse_qs(urlsplit(response.url).query).get("filename")
    raw = names[0] if names else f"episode_{label}.mp4"
    return re.sub(r"[^\w.-]", "", raw, flags=re.ASCII) or f"episode_{label}.mp4"


class Board:
    """Pannello con una barra totale e una barra per ogni episodio in corso."""

    def __init__(self, title: str, size: int) -> None:
        self.bars = Progress(
            "{task.description}",
            SpinnerColumn(),
            BarColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            "•",
            TimeRemainingColumn(),
        )
        self.total = self.bars.add_task("[cyan]Totale", total=size)
        self.size = size
        self.view = Panel.fit(self.bars, title=f"[b]{title}", border_style="red", padding=(1, 1))

    def start(self, index: int) -> TaskID:
        return self.bars.add_task(f"[cyan]Episodio {index}/{self.size}", total=100)

    def done(self, bar: TaskID) -> None:
        self.bars.update(bar, completed=100, visible=False)
        self.bars.advance(self.total)

    def failed(self, bar: TaskID, index: int) -> None:
        self.bars.update(bar, description=f"[red]Episodio {index}/{self.size} fallito")


def fetch_file(link: str, label: str, folder: Path, report: Callable[[float], None]) -> Path:
    """Scarica un episodio in ``folder``; ``report`` riceve la percentuale."""
    for attempt in range(1, settings.DOWNLOAD_ATTEMPTS + 1):
        try:
            # Il cookie del sito non va ai server dei video: browser_headers()
            # senza site=True non lo aggiunge.
            with curl.Session(impersonate=IMPERSONATE) as session, session.stream(
                "GET",
                link,
                headers=browser_headers(),
                timeout=settings.STREAM_TIMEOUT,
            ) as response:
                response.raise_for_status()
                target = folder / file_name_for(response, label)
                size = int(response.headers.get("Content-Length") or 0)
                log.info("Episodio %s -> %s (%d byte)", label, target, size)

                written = 0
                with target.open("wb") as sink:
                    for chunk in response.iter_content(chunk_size=settings.CHUNK_SIZE):
                        sink.write(chunk)
                        written += len(chunk)
                        if size:
                            report(min(100.0, written * 100 / size))

            if not written:
                raise OSError("il server ha restituito un file vuoto")
            return target

        except RequestException as error:
            if attempt == settings.DOWNLOAD_ATTEMPTS:
                log.error("Episodio %s: download fallito (%s)", label, type(error).__name__)
                raise
            pause = 10 * attempt + random.uniform(1, 2)  # noqa: S311
            log.warning(
                "Episodio %s: %s su %s, riprovo tra %.0fs",
                label, type(error).__name__, redact(link), pause,
            )
            time.sleep(pause)

    raise AssertionError("unreachable")


def download_all(title: str, queue: list[tuple[str, str]], folder: Path) -> None:
    """Scarica la coda con un numero limitato di download in parallelo."""
    if not queue:
        log.warning("Nessun episodio da scaricare")
        return

    board = Board(title, len(queue))

    def job(index: int, label: str, link: str) -> None:
        bar = board.start(index)
        try:
            fetch_file(link, label, folder, lambda pct: board.bars.update(bar, completed=pct))
        except Exception:
            board.failed(bar, index)
            raise
        board.done(bar)

    with Live(board.view, refresh_per_second=10), ThreadPoolExecutor(
        settings.PARALLEL_DOWNLOADS,
    ) as pool:
        futures = {
            pool.submit(job, index, label, link): label
            for index, (label, link) in enumerate(queue, start=1)
        }
        for future in as_completed(futures):
            label = futures[future]
            if future.exception() is None:
                log.info("Episodio %s completato", label)
            else:
                log.error("Episodio %s fallito", label, exc_info=future.exception())
