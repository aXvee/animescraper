"""Valori di configurazione condivisi."""

from pathlib import Path

OUTPUT_DIRNAME = "Downloads"
QUEUE_FILE = Path("URLs.txt")

API_CONCURRENCY = 2
API_PAUSE = (0.5, 1.5)  # secondi di attesa casuale prima di ogni chiamata API
PARALLEL_DOWNLOADS = 2

API_ATTEMPTS = 4
DOWNLOAD_ATTEMPTS = 4

PAGE_TIMEOUT = 10.0
API_TIMEOUT = 60.0
STREAM_TIMEOUT = 10.0

CHUNK_SIZE = 1024 * 1024
