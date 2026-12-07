# Dockerfile per AnimeUnityDownloader (tool da riga di comando, nessuna porta esposta)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Installa prima le dipendenze per sfruttare la cache dei layer
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copia il codice del progetto
COPY . .

# Utente non root + cartella di destinazione dei download
RUN useradd --create-home appuser \
    && mkdir -p /downloads \
    && chown -R appuser /app /downloads
USER appuser

# I file scaricati finiscono in /downloads/Downloads (vedi --custom-path)
VOLUME ["/downloads"]

# Con ENTRYPOINT puoi passare gli argomenti direttamente a docker run.
# Default: batch download da URLs.txt, salvando nel volume /downloads
ENTRYPOINT ["python3"]
CMD ["main.py", "--custom-path", "/downloads"]