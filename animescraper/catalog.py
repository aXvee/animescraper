"""Lettura della serie: titolo, elenco episodi e link di download.

La pagina della serie (o di un suo episodio) contiene un attributo ``data-page``
con un JSON che descrive la serie. Da lì si ricavano l'id e il dominio, poi le
API del sito danno l'elenco degli episodi e, per ognuno, le qualità scaricabili.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from dataclasses import dataclass
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from animescraper.net import JsonApi

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Show:
    """Una serie come descritta dalla sua pagina."""

    title: str
    show_id: int
    origin: str
    language: str | None


@dataclass(frozen=True)
class Episode:
    """Un episodio dell'elenco: ``first``/``last`` coprono gli episodi doppi."""

    episode_id: int
    label: str
    first: float
    last: float
    videos: tuple[dict, ...]


@dataclass(frozen=True)
class Selection:
    """Quali episodi scaricare: un elenco esplicito oppure un intervallo."""

    numbers: frozenset[float] | None = None
    start: int | None = None
    end: int | None = None
    language: str | None = None  # es. "ita"; None = lingua della pagina aperta


def parse_show(page_url: str, html: str) -> Show:
    """Ricava la serie dal JSON ``data-page`` della pagina."""
    node = BeautifulSoup(html, "html.parser").find(attrs={"data-page": True})
    if node is None:
        raise ValueError(f"{page_url}: la pagina non contiene i dati della serie")

    props = json.loads(node["data-page"])["props"]
    parts = urlsplit(props.get("ziggy", {}).get("location") or page_url)
    return Show(
        title=props["anime"]["title"].strip(),
        show_id=props["anime"]["id"],
        origin=f"{parts.scheme}://{parts.netloc}",
        language=(props.get("video") or {}).get("language"),
    )


def _to_episode(raw: dict) -> Episode:
    first = float(raw["seq_number_start"])
    return Episode(
        episode_id=raw["id"],
        label=str(raw["number"]),
        first=first,
        last=float(raw.get("seq_number_end") or first),
        videos=tuple(video for video in raw["videos"] if not video.get("is_hidden")),
    )


async def list_episodes(api: JsonApi, show: Show) -> list[Episode]:
    """Tutti gli episodi della serie; l'API li restituisce a blocchi."""
    path = f"/api/anime/{show.show_id}/episodes"
    head = await api.get(path, start=1)
    step = head.get("tab_size") or 120
    rest = await asyncio.gather(
        *(api.get(path, start=offset)
          for offset in range(head["start"] + step, (head.get("total") or 0) + 1, step)),
    )
    return [_to_episode(raw) for block in (head, *rest) for raw in block["episodes"]]


def _fail(message: str) -> None:
    log.error(message)
    sys.exit(1)


def select(episodes: list[Episode], wanted: Selection) -> list[Episode]:
    """Filtra gli episodi secondo la selezione; esce se l'intervallo non è valido."""
    if wanted.numbers:
        return [ep for ep in episodes if ep.first in wanted.numbers]

    newest = max((ep.last for ep in episodes), default=0)
    start, end = wanted.start, wanted.end
    if start is not None and not 1 <= start <= newest:
        _fail(f"L'episodio iniziale deve essere tra 1 e {newest:g}.")
    if start is not None and end is not None and start > end:
        _fail("L'episodio iniziale non può superare quello finale.")
    if end is not None and end > newest:
        _fail(f"L'episodio finale deve essere tra 1 e {newest:g}.")

    return [
        ep for ep in episodes
        if (start is None or ep.first >= start) and (end is None or ep.first <= end)
    ]


def pick_offer(
    show: Show, episode: Episode, offers: list[dict], language: str | None,
) -> dict | None:
    """Download dell'episodio nella lingua voluta, tra quelli offerti dal sito.

    Si sceglie tra i download e non tra i video dell'episodio: il sito marca
    alcuni video come nascosti (es. il doppiaggio ITA, quando il lettore mostra
    il giapponese) ma li offre comunque da scaricare.

    Con ``language`` esplicita accetta solo quella lingua; altrimenti preferisce
    la lingua della pagina aperta e, se manca, un video visibile dell'episodio.
    """
    wanted = language or show.language
    offer = next((o for o in offers if o.get("language") == wanted), None)
    if offer is not None or language:
        return offer
    visible = {video["id"] for video in episode.videos}
    return next((o for o in offers if o["id"] in visible), offers[0] if offers else None)


async def download_link(
    api: JsonApi, show: Show, episode: Episode, language: str | None = None,
) -> str | None:
    """Link di download dell'episodio alla qualità più alta disponibile."""
    offers = [
        offer
        for offer in await api.get(f"/api/episodes/{episode.episode_id}/downloads")
        if offer.get("renditions")
    ]
    offer = pick_offer(show, episode, offers, language)
    if offer is None:
        available = ", ".join(sorted({o.get("language") or "?" for o in offers}))
        log.warning(
            "Episodio %s: nessun video scaricabile%s (lingue disponibili: %s)",
            episode.label, f" in {language}" if language else "", available or "nessuna",
        )
        return None

    quality = max(rendition["quality"] for rendition in offer["renditions"])
    return f"{show.origin}/episode-videos/{offer['id']}/download?quality={quality}"


async def build_queue(show: Show, wanted: Selection) -> list[tuple[str, str]]:
    """Coppie (etichetta episodio, link) da scaricare, in ordine di episodio."""
    async with JsonApi(show.origin) as api:
        episodes = await list_episodes(api, show)
        chosen = select(episodes, wanted)
        log.info(
            "Selezionati %d episodi su %d, lingua %s",
            len(chosen), len(episodes), wanted.language or show.language or "non indicata",
        )
        links = await asyncio.gather(
            *(download_link(api, show, ep, wanted.language) for ep in chosen),
        )

    queue = []
    for episode, link in zip(chosen, links):
        if link is None:
            continue
        log.info("Episodio %s in coda", episode.label)
        queue.append((episode.label, link))
    return queue
