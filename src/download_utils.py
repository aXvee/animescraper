"""Utilities for handling file downloads with progress tracking."""

from __future__ import annotations

import logging
import re
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import TYPE_CHECKING, Callable
from urllib.parse import unquote

from .config import (
    DOWNLOAD_WORKERS,
    LARGE_FILE_CHUNK_SIZE,
    TASK_COLOR,
    THRESHOLDS,
)

if TYPE_CHECKING:
    from requests import Response
    from rich.progress import Progress


def remove_special_characters(input_string: str) -> str:
    """Remove special characters from the input string."""
    return re.sub(r"[^a-zA-Z0-9_.-]", "", input_string)


def get_episode_filename(download_link: str) -> str | None:
    """Extract the file name from the provided episode download link."""
    if download_link:
        try:
            filename = unquote(download_link.split("=")[-1])  # Original name
            return remove_special_characters(filename)        # Cleaned name

        except IndexError as indx_err:
            message = f"Error while extracting the file name: {indx_err}"
            logging.exception(message)

    return None


def get_chunk_size(file_size: int) -> int:
    """Determine the optimal chunk size based on the file size."""
    for threshold, chunk_size in THRESHOLDS:
        if file_size < threshold:
            return chunk_size

    return LARGE_FILE_CHUNK_SIZE


def save_file_with_progress(
    response: Response,
    final_path: str | Path,
    task_info: tuple,
) -> None:
    """Save a file to the specified path while tracking and updating progress."""
    job_progress, task, overall_task = task_info
    content_length = response.headers.get("Content-Length")
    try:
        file_size = int(content_length) if content_length is not None else -1
    except ValueError:
        file_size = -1

    chunk_size = get_chunk_size(file_size)
    total_downloaded = 0

    logging.info(
        "Response received (status=%s, content-type=%s, content-length=%s)",
        response.status_code,
        response.headers.get("Content-Type", "unknown"),
        content_length or "unknown",
    )
    if file_size <= 0:
        logging.warning("Response has no usable Content-Length; progress is indeterminate")

    with Path(final_path).open("wb") as file:
        for chunk in response.iter_content(chunk_size=chunk_size):
            if chunk:
                file.write(chunk)
                total_downloaded += len(chunk)
                if file_size > 0:
                    progress_percentage = min((total_downloaded / file_size) * 100, 100)
                    job_progress.update(task, completed=progress_percentage)

    if total_downloaded == 0:
        raise OSError("The server returned an empty response body")

    job_progress.update(task, completed=100, visible=False)
    job_progress.advance(overall_task)
    logging.info("Saved %d bytes to %s", total_downloaded, final_path)


def manage_running_tasks(
    futures: dict[Future[None], tuple[int, int, int]],
    job_progress: Progress,
) -> None:
    """Show running tasks and log their completion or failure."""
    pending = set(futures)
    visible: set[Future[None]] = set()

    while pending:
        for future in pending - visible:
            if future.running():
                job_progress.update(futures[future][0], visible=True)
                visible.add(future)

        completed, pending = wait(
            pending,
            timeout=0.1,
            return_when=FIRST_COMPLETED,
        )
        for future in completed:
            task, episode_number, total_episodes = futures[future]
            try:
                future.result()
            except Exception:
                logging.exception(
                    "Episode %d/%d failed",
                    episode_number,
                    total_episodes,
                )
                job_progress.update(
                    task,
                    description=(
                        f"[red]Episode {episode_number}/{total_episodes} failed"
                    ),
                    visible=True,
                )
            else:
                logging.info(
                    "Episode %d/%d completed",
                    episode_number,
                    total_episodes,
                )


def run_in_parallel(
    func: Callable[..., None],
    items: list,
    job_progress: Progress,
    *args: tuple,
) -> None:
    """Execute a function in parallel for a list of items, updating progress."""
    num_items = len(items)
    futures: dict[Future[None], tuple[int, int, int]] = {}

    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as executor:
        logging.info(
            "Starting %d episode task(s) with %d download worker(s)",
            num_items,
            DOWNLOAD_WORKERS,
        )
        overall_task = job_progress.add_task(
            f"[{TASK_COLOR}]Progress", total=num_items, visible=True,
        )
        for indx, item in enumerate(items):
            task = job_progress.add_task(
                f"[{TASK_COLOR}]Episode {indx + 1}/{num_items}",
                total=100,
                visible=False,
            )
            task_info = (job_progress, task, overall_task)
            future = executor.submit(func, item, *args, task_info)
            futures[future] = (task, indx + 1, num_items)

        if not futures:
            logging.warning("No episode video URLs were collected; nothing to download")
        else:
            manage_running_tasks(futures, job_progress)
