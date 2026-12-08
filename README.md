<img src="brand/logo.png" alt="El Oído logo" width="140">

# El Oído

A personal tool to learn the songs of a salsa musicality competition by ear. For every song it:

- splits the song into layers (lead, coro, drums, bass, piano, brass, congas and more),
- finds the beats and the "1", with counts written On2 style (2 and 6 marked),
- marks breaks, big hits, rolls and sections (intro, verse, montuno, mambo, solo, ending),
- builds a song map, finds patterns across songs, and runs a practice app you open on your phone at home.

Status: in development (December 2026). Cards: `board.md`. Specs: `specs/`.

## No music in this repo
Audio, layers and clips stay on your own laptop (`audio/` and `stems/` are git-ignored). Bring your own bought songs.

## Quick start on a new laptop
Tested on macOS with an Apple chip. Other systems should work but are not tested.

1. Clone the repo and open it in VS Code.
2. In the terminal: `brew install python@3.12 ffmpeg node@24`, then put Node 24 on your PATH (see `specs/EO-02.md`).
3. `npm install -g n8n`, then start it with `NODES_EXCLUDE="[]" n8n start`.
4. `python3.12 -m venv .venv`, then run `notebooks/EO-02_install.ipynb` (it installs `requirements.txt` and checks every tool).
5. Copy `.env.example` to `.env` and fill in what you use. Optional parts can stay empty:
   - no `MVSEP_API_KEY`: cloud layers are skipped
   - no `GOOGLE_SHEET_ID`: song maps stay as files
6. Put your songs in `audio/` and run `notebooks/EO-03_songs.ipynb` to match them to `data/songs.csv`, or add your own songs with `add_song()`.
7. Import the workflows from `n8n/`, set `REPO_PATH` once, and run "El Oído: Run all".
8. Start the practice app: `.venv/bin/python practice/app.py`.

## Setup
Commands that worked on a MacBook Air (Apple chip), run in the VS Code terminal:

```bash
brew install python@3.12 ffmpeg node@24
echo 'export PATH="/opt/homebrew/opt/node@24/bin:$PATH"' >> ~/.zshrc
npm install -g n8n
NODES_EXCLUDE="[]" n8n start
python3.12 -m venv .venv
```

- `brew install`: Python 3.12, ffmpeg and Node 24.
- `echo ... >> ~/.zshrc`: puts Node 24 on your PATH; open a new terminal after it.
- `npm install -g n8n`: installs n8n (npm, not Docker).
- `NODES_EXCLUDE="[]" n8n start`: starts n8n with Execute Command on; open http://localhost:5678 and create the owner account. Keep this terminal open.
- `python3.12 -m venv .venv`: run it in the repo root.
- In VS Code pick `.venv` as the kernel and run `notebooks/EO-02_install.ipynb`.

## Folders
```
specs/          one spec per card
notebooks/      one task notebook per card
src/            pipeline scripts
n8n/            workflow exports (no credentials)
data/           song list, reviews, logs
data/results/   song maps and patterns
practice/       practice app
brand/          logo.png and favicon.png (swap the file to change the logo)
audio/          your songs (git-ignored)
stems/          layer files (git-ignored)
secrets/        Google key file (git-ignored)
```
