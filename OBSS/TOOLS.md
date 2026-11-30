# Strumenti di build (`obss.py`)

`obss.py` è lo strumento unico con cui viene costruito e pubblicato OBSS.
Sostituisce i vecchi `ddn.sh`, `kdp.sh`, `pages.py`, `latex2markdown.sh`,
`Latex2MarkDown.java` e `obsv2_wiki_script.js`.

## Requisiti

- Python **3.10+** (solo libreria standard)
- `latexmk` con XeLaTeX (TeX Live)
- `git`
- opzionali: `qpdf` (linearizzazione PDF), `pdfinfo` (controlli KDP)

Lo script è pensato per Linux/Unix (usa `fcntl` per il lock).

## Uso

```bash
./ddn.sh                 # build completa + domande interattive
./ddn.sh -y              # nessuna domanda (commit sì, wiki/Pages/release no)
./ddn.sh -y --no-git     # solo build, senza toccare git
./kdp.sh                 # solo l'interno KDP senza copertina
./obss.py --help
```

Senza opzioni `ddn.sh` esegue:

1. estrazione delle sezioni in `sezioni/`
2. varianti `-noimage` e `-nocopertina` (KDP)
3. compilazione parallela di IT, EN, noimage e KDP
4. verifica PDF, `qpdf --linearize`, controlli KDP
5. conversione LaTeX → Markdown e `markdown-separati/`
6. commit/push git (solo la cartella `OBSS`)
7. copia asset in `per versione/`

Alla fine chiede se aggiornare la wiki, pubblicare GitHub Pages e creare la release.

## Configurazione

Variabili d'ambiente principali:

| Variabile | Default | Note |
|---|---|---|
| `FILE1` / `FILE2` | `OBSSv2.tex` / `OBSSv2-eng.tex` | sorgenti LaTeX |
| `COVER_MARKER` | `Fantasy Adventure Game` | riga rimossa per la versione KDP |
| `REPO_OWNER` / `REPO_NAME` | `buzzqw` / `TUS` | repository GitHub |
| `PAGES_REPO` | `OBSS-Pages` | repository GitHub Pages |
| `JOBS` | `4` | compilazioni parallele |
| `BUILD_ROOT` | `/dev/shm/obss-build` | directory di build |
| `GITHUB_TOKEN` | — | token GitHub (altrimenti `.token`) |

Il token può essere messo in `.token` nella forma `githubtoken=...` (file
ignorato da git) oppure passato nella variabile `GITHUB_TOKEN`.

## Note

- Lo strumento è **specifico per OBSS**: nomi file, marcatore copertina, lista
  asset e repository sono quelli di questo progetto.
- La prima esecuzione rigenera `OBSSv2.md`, `OBSSv2-eng.md`,
  `markdown-separati/` e il sito Pages: è normale vedere un diff.
- Il token non viene scritto su disco né in `.git/config`; viene usato solo per
  il push e redatto nei messaggi di errore.

## Licenza

Il codice è distribuito con licenza **GPL-3.0-or-later**, come il convertitore
`Latex2MarkDown.java` da cui deriva il porting. I frammenti di testo del manuale
incorporati nelle regole di post-processing restano sotto **CC BY-SA 4.0**,
come il resto del manuale OBSS.
