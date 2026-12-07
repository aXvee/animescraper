# animescraper

Scarica una serie anime episodio per episodio, con più download in parallelo e
una barra di avanzamento per ogni episodio.

## Installazione

```bash
git clone git@github.com:aXvee/animescraper.git
cd animescraper
pip install -r requirements.txt
```

Serve Python 3.10 o più recente.

## Uso

```bash
python3 -m animescraper <url> [--start N] [--end N] [--episodes LISTA] [--custom-path DIR]
```

- `<url>`: la pagina della serie o di un suo episodio. La lingua dell'episodio
  aperto (es. ITA) viene usata per tutti gli altri, quando disponibile.
- `--start` / `--end`: intervallo di episodi, estremi inclusi. Si possono usare
  anche da soli.
- `--episodes`: episodi specifici, separati da virgole o spazi
  (`--episodes 3,7,12` oppure `--episodes 3 7 12`).
- `--custom-path`: i file vanno in `DIR/Downloads/<titolo>`. Senza questa
  opzione vanno in `./Downloads/<titolo>`.

Ogni episodio viene scaricato alla qualità più alta disponibile.

### Più serie in una volta

Senza URL, il programma legge `URLs.txt` (un URL per riga), scarica tutte le
serie e alla fine svuota il file:

```bash
python3 -m animescraper
```

### Log

I log vanno su stderr, quindi si possono salvare separandoli dalle barre di
avanzamento:

```bash
python3 -m animescraper <url> 2> animescraper.log
```

## Docker

```bash
docker build -t animescraper .
docker run --rm -it -v "$PWD/out:/downloads" animescraper <url> --start 1 --end 12
docker run --rm -it -v "$PWD/URLs.txt:/app/URLs.txt" -v "$PWD/out:/downloads" animescraper
```

## Licenza e crediti

Basato su [AnimeUnityDownloader](https://github.com/Lysagxra/AnimeUnityDownloader)
di Lysagxra. Distribuito con licenza GPL-3.0, vedi [LICENSE](LICENSE).
