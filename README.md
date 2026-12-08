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
python3 -m animescraper <url> [--start N] [--end N] [--episodes LISTA] [--language LINGUA] [--custom-path DIR]
```

- `<url>`: la pagina della serie o di un suo episodio. La lingua dell'episodio
  aperto (es. ITA) viene usata per tutti gli altri, quando disponibile.
- `--start` / `--end`: intervallo di episodi, estremi inclusi. Si possono usare
  anche da soli.
- `--episodes`: episodi specifici, separati da virgole o spazi
  (`--episodes 3,7,12` oppure `--episodes 3 7 12`).
- `--language`: scarica solo i video in quella lingua (es. `ita`, `jpn`); gli
  episodi che non ce l'hanno vengono saltati e segnalati. Su AnimeUnity la
  versione doppiata è spesso una scheda separata, con "(ITA)" nel titolo.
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

Con il cookie di Cloudflare (vedi sotto) aggiungi `--env-file .env`:

```bash
docker run --rm -it --env-file .env -v "$PWD/out:/downloads" animescraper <url>
```

Tra una chiamata al sito e l'altra il programma aspetta 2-4 secondi a caso, per
non farsi limitare da Cloudflare. Si cambia con `ANIMESCRAPER_PAUSE` (in `.env` o
con `-e`): `3` per una pausa fissa, `2-4` per una casuale tra 2 e 4 secondi.

## Se Cloudflare blocca le richieste (HTTP 403)

Il programma si presenta come un browser vero, ma se il sito chiede la verifica
di Cloudflare ("Just a moment...") servono il cookie e lo user-agent del tuo
browser:

1. Apri il sito nel browser e aspetta che la pagina si carichi.
2. Premi F12 e apri la scheda **Rete** (Network), poi ricarica la pagina (F5).
3. Clicca la prima richiesta della lista (la pagina stessa) e, in
   **Intestazioni della richiesta** (Request Headers), copia:
   - il valore di `Cookie` (tutta la riga), oppure solo `cf_clearance=...`;
   - il valore di `User-Agent`.
4. Copia `.env.example` in `.env` e incolla i due valori:

   ```
   ANIMESCRAPER_COOKIE=cf_clearance=...
   ANIMESCRAPER_USER_AGENT=Mozilla/5.0 ...
   ```

   Senza Docker: `export ANIMESCRAPER_COOKIE='...'` e
   `export ANIMESCRAPER_USER_AGENT='...'` prima di avviare il programma.

Il cookie vale solo con lo stesso user-agent e lo stesso indirizzo IP del
browser. Controlla l'IP del browser aprendo `https://<sito>/cdn-cgi/trace`
(riga `ip=`): se è IPv6 (contiene `:`), con Docker Desktop aggiungi
`--network host` e metti `ANIMESCRAPER_IP=6` in `.env`, altrimenti il programma
può uscire in IPv4, con un indirizzo diverso da quello del cookie:

```bash
docker run --rm -it --network host --env-file .env -v "$PWD/out:/downloads" animescraper <url>
```

Il cookie scade dopo qualche ora o giorno: quando il programma torna a dare
403, ripeti i passi. Il cookie dà accesso al sito a nome tuo: tienilo in `.env`
(ignorato da git) e non condividerlo.

## Licenza e crediti

Basato su [AnimeUnityDownloader](https://github.com/Lysagxra/AnimeUnityDownloader)
di Lysagxra. Distribuito con licenza GPL-3.0, vedi [LICENSE](LICENSE).
