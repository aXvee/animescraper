"""Module for automating the process of scraping anime videos based on episode ranges.

AnimeUnity pages are rendered with Inertia: the anime/episode page embeds a JSON
``data-page`` payload with the anime id. Every episode video exposes a download
endpoint (``/episode-videos/{video}/download?quality=N``) that redirects to the
direct MP4 file, so the crawler collects those URLs and hands them to the download
queue.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from src.config import (
    ANIME_NAME_PATTERN,
    CRAWLER_WORKERS,
    prepare_headers,
)

from .crawler_utils import (
    episode_in_range,
    extract_name_from_title_tag,
    fetch_with_retries,
    validate_episode_range,
)

if TYPE_CHECKING:
    from bs4 import BeautifulSoup

HEADERS = {**prepare_headers(), "Accept": "application/json"}


def extract_page_data(soup: BeautifulSoup) -> dict:
    """Return the Inertia ``data-page`` JSON payload embedded in an AnimeUnity page."""
    container = soup.find(attrs={"data-page": True})
    if container is None:
        raise ValueError("The page has no Inertia data-page payload")

    return json.loads(container["data-page"])


class Crawler:
    """class responsible for crawling an anime.

    Read the episode list from the AnimeUnity API and build, for each selected
    episode, the URL of its download endpoint.
    """

    def __init__(
        self,
        page_data: dict,
        start_episode: int | None,
        end_episode: int | None,
        episodes: list[int] | None = None,
    ) -> None:
        """Initialize the crawler from the page's Inertia payload."""
        props = page_data["props"]
        parsed = urlparse(props["ziggy"]["location"])
        self.base_url = f"{parsed.scheme}://{parsed.netloc}"
        self.anime_id = props["anime"]["id"]
        self.preferred_language = (props.get("video") or {}).get("language")
        self.start_episode = start_episode
        self.end_episode = end_episode
        self.episodes = episodes
        self.semaphore = asyncio.Semaphore(CRAWLER_WORKERS)

    async def collect_download_urls(self) -> list[str]:
        """Collect the download URL of every selected episode, in episode order."""
        episodes = await self._get_all_episodes()
        selected = self._filter_episodes(episodes)
        logging.info("Selected %d of %d episode(s)", len(selected), len(episodes))

        results = await asyncio.gather(
            *(self._get_download_url(episode) for episode in selected),
        )

        download_urls = []
        for episode, url in zip(selected, results):
            if url is None:
                logging.warning("Episode %s has no downloadable video", episode["number"])
                continue
            logging.info("Episode %s queued: %s", episode["number"], url)
            download_urls.append(url)

        return download_urls

    # Static methods
    @staticmethod
    def extract_anime_name(soup: BeautifulSoup, url: str | None = None) -> str | None:
        """Extract the anime name from the provided BeautifulSoup object."""
        try:
            try:
                return extract_page_data(soup)["props"]["anime"]["title"].strip()
            except (ValueError, KeyError, TypeError):
                pass

            title_container = soup.find("h1", {"class": "title"})
            if title_container is not None:
                return title_container.get_text().strip()

            # Fallback: Extract from HTML title tag
            title_tag = soup.find("title")
            if title_tag and title_tag.string:
                return extract_name_from_title_tag(title_tag)

            # If all else fails, try meta og:title
            og_title = soup.find("meta", property="og:title")
            if og_title:
                return og_title.get("content", "")

            # Last resort: Extract from URL
            if url:
                # URL pattern: /anime/ID-anime-name
                match = re.search(ANIME_NAME_PATTERN, url)
                if match:
                    return match.group(1).replace("-", " ").title()

        except AttributeError as attr_err:
            message = f"Error extracting anime name: {attr_err}"
            logging.exception(message)
            return ""

        logging.error("Could not extract anime name from any source")
        return None

    # Private methods
    async def _fetch_json(self, url: str, params: dict | None = None) -> dict | list:
        response = await fetch_with_retries(
            url,
            self.semaphore,
            headers=HEADERS,
            params=params,
        )
        return response.json()

    async def _get_all_episodes(self) -> list[dict]:
        """Fetch every episode of the anime; the API returns them in tabs."""
        api_url = f"{self.base_url}/api/anime/{self.anime_id}/episodes"
        first = await self._fetch_json(api_url, {"start": 1})
        episodes = list(first["episodes"])
        tab_size = first.get("tab_size") or 120
        total = first.get("total") or 0

        starts = range(first["start"] + tab_size, total + 1, tab_size)
        pages = await asyncio.gather(
            *(self._fetch_json(api_url, {"start": start}) for start in starts),
        )
        for page in pages:
            episodes.extend(page["episodes"])

        return episodes

    def _filter_episodes(self, episodes: list[dict]) -> list[dict]:
        """Keep only the episodes requested with --episodes or --start/--end."""
        if self.episodes:
            wanted = {float(episode) for episode in self.episodes}
            return [
                episode for episode in episodes
                if float(episode["seq_number_start"]) in wanted
            ]

        last_episode = max(
            (
                episode["seq_number_end"] or episode["seq_number_start"]
                for episode in episodes
            ),
            default=0,
        )
        validate_episode_range(self.start_episode, self.end_episode, last_episode)
        return [
            episode for episode in episodes
            if episode_in_range(
                str(episode["seq_number_start"]),
                self.start_episode,
                self.end_episode,
            )
        ]

    def _pick_video(self, episode: dict) -> dict | None:
        """Choose the episode's video, preferring the language of the given page."""
        videos = [video for video in episode["videos"] if not video.get("is_hidden")]
        for video in videos:
            if video.get("language") == self.preferred_language:
                return video
        return videos[0] if videos else None

    async def _get_download_url(self, episode: dict) -> str | None:
        """Return the download URL of the episode's video at its best quality."""
        video = self._pick_video(episode)
        if video is None:
            return None

        downloads = await self._fetch_json(
            f"{self.base_url}/api/episodes/{episode['id']}/downloads",
        )
        renditions = next(
            (item["renditions"] for item in downloads if item["id"] == video["id"]),
            [],
        )
        if not renditions:
            return None

        quality = max(rendition["quality"] for rendition in renditions)
        return (
            f"{self.base_url}/episode-videos/{video['id']}/download?quality={quality}"
        )
