FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY animescraper ./animescraper

RUN useradd --create-home scraper \
    && mkdir -p /downloads \
    && chown -R scraper /app /downloads
USER scraper

# I file finiscono in /downloads/Downloads/<titolo>
VOLUME ["/downloads"]

# Gli argomenti di `docker run` vanno direttamente al programma.
# Senza URL scarica tutto quello che c'è in /app/URLs.txt.
ENTRYPOINT ["python3", "-m", "animescraper", "--custom-path", "/downloads"]
