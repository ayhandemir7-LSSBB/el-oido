<img src="brand/logo.png" alt="El Oído logo" width="140">

# El Oído

A personal tool to learn the songs of a salsa musicality competition by ear. For every song it:

- splits the song into layers (lead, coro, drums, bass, piano, brass, congas and more),
- finds the beats and the "1", with counts written On2 style (2 and 6 marked),
- marks breaks, big hits, rolls and sections (intro, verse, montuno, mambo, solo, ending),
- builds a song map: a readable file per song, plus a song map in Airtable (optional) with play links that open the practice app at that moment,
- finds patterns across songs,
- runs a practice app you open on your phone at home, with flowing layer lanes and Solo/Mute per layer.

## Status
December 2026. EO-01 to EO-11 are built and tested on the pilot songs #2, #18 and #49; EO-12 (add a song) is in review; EO-13 (lyrics, lane levels, wide Song layout, new songs without cloud layers) is in progress. Cards: `board.md`. Specs: `specs/`.

## No music in this repo
Audio, layers and clips stay on your own laptop (`audio/` and `stems/` are git-ignored). Bring your own bought songs.

## Quick start on a new laptop
Tested on macOS with an Apple chip. Other systems should work but are not tested.

1. Clone the repo and open it in VS Code.
2. In the terminal: `brew install python@3.12 ffmpeg node@24`, then put Node 24 on your PATH (see `specs/EO-02.md`).
3. `npm install -g n8n`, then start it with `NODES_EXCLUDE="[]" n8n start`.
4. `python3.12 -m venv .venv`, then run `notebooks/EO-02_install.ipynb` (it installs `requirements.txt` and checks every tool).
5. Copy `.env.example` to `.env` and fill in what you use (see Settings). Optional parts can stay empty.
6. Put your songs in `audio/` and run `notebooks/EO-03_songs.ipynb` to match them to `data/songs.csv`, or add your own songs with `add_song()` in `src/songs.py`.
7. n8n (details in the n8n section below):
   - import `n8n/el_oido_run_song.json` and `n8n/el_oido_run_all.json`
   - set `REPO_PATH` in the Settings node of both workflows
   - make the Header Auth credential (Name `X-El-Oido-Secret`, Value = `N8N_WEBHOOK_SECRET`) and pick it in Run song's Webhook node
   - in Run all, node Run song: pick "El Oído: Run song" from the list and map `id`
   - publish Run song, then run "El Oído: Run all"
8. Practice app: `caffeinate -i .venv/bin/python practice/app.py` (`caffeinate -i` keeps the Mac awake while the app runs), then open `APP_BASE_URL` on the phone and log in with `APP_PASSWORD`. With `APP_SHARE=true` the share link changes at every start: copy it to your phone.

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

## Settings
Your settings live in `.env` (a copy of `.env.example`; never commit it). An empty optional key switches its part off.

| Key | What it does | When empty |
|---|---|---|
| `APP_BASE_URL` | Address of the practice app (your laptop's local name, port 7860); the play links in the song maps and Airtable are built from it | play links stay empty; `src/song_map.py` prints a WARNING |
| `APP_PASSWORD` | Password for the practice app (anyone on your Wi-Fi could open it) | the practice app does not start |
| `APP_SHARE` | `true` also opens a Gradio share link while the Mac is on, to practice away from home (D21); needs `APP_PASSWORD`; the link changes at every start | `false`: home Wi-Fi only, no share link |
| `MVSEP_API_KEY` | Your MVSep key for the cloud layers (`src/split_cloud.py`) | the cloud step prints SKIP |
| `LYRICS_MODEL` | Whisper model for the lyrics step (`src/lyrics.py`, runs on the laptop, downloaded on first use); the `turbo` models do not translate | `medium` |
| `AIRTABLE_TOKEN` | Your Airtable personal access token (`src/song_map.py`) | Airtable prints SKIP; song maps stay files only |
| `AIRTABLE_BASE_ID` | Your Airtable base id | Airtable prints SKIP |
| `N8N_WEBHOOK_URL` | Run song's webhook; the tap page calls it after a tap | the tap page saves the tap and re-runs beats; run events, sections and the map yourself |
| `N8N_WEBHOOK_SECRET` | Value of the `X-El-Oido-Secret` header, the same value as the n8n Header Auth credential | the tap page sends no header, so Run song's webhook refuses the call |

## The pipeline
Eight steps per song, in this order. Every step runs for one song id, prints SKIP when its output is already there, and redoes with `--force`.

| # | from_step | Script | What it writes |
|---|---|---|---|
| 1 | `local` | `src/split_local.py` | `stems/NN/local/`: Demucs 6 stems (vocals, drums, bass, piano, guitar, other), lead and coro (karaoke model), drum parts kit_*.mp3 (DrumSep) |
| 2 | `cloud` | `src/split_cloud.py` | `stems/NN/cloud/`: 7 MVSep layers (brass, woodwind, violin, piano, congas, bells, percussion); one row per job in `data/cloud_log.csv` |
| 3 | `layers` | `src/layers.py` | `data/results/NN_layers.json` (keep or drop per layer, lanes, mix_lanes, flags); this song's rows in `data/layer_flags.csv` |
| 4 | `beats` | `src/beats.py` | `data/results/NN_beats.json` (beats, BPM, counts, the "1"); `stems/NN/check_click.mp3` (the song with a click on every 1 and a soft click on 2 and 6) |
| 5 | `events` | `src/events.py` | `data/results/NN_events.json` (stops, breaks, bass out, hits and rolls, on the count) |
| 6 | `sections` | `src/sections.py` | `data/results/NN_sections.json` (sections, singer entries, call and response, lead instrument) |
| 7 | `map` | `src/song_map.py` | `data/results/NN_map.json` (with `levels`: how loud each lane plays per 8-count, measured) and NN_map.md; the Songs row and Moments rows in Airtable (optional); `data/airtable_sync.csv` |
| 8 | `lyrics` | `src/lyrics.py` | `data/results/NN_lyrics.json`: the sung lines in Spanish with English under each, by Whisper on the laptop (faster-whisper, nothing uploaded; a guess, it mishears lines); git-ignored, as lyrics are copyrighted. No vocals stem = SKIP |

Three ways to run:

1. **One step:** `.venv/bin/python src/run_step.py STEP --id N [--force] [--from-step S] [--skip-cloud]`, with STEP one of the from_step names. `--from-step S` skips the steps before S and forces S and later; `--skip-cloud` skips the cloud step. It adds one row per call to `data/run_log.csv` (song, step, status, seconds, when) and ends with `STATUS done`, `STATUS skip` or `STATUS failed`. `run_step.py --songs` prints the song ids with audio, pilots first. A script also runs on its own (`.venv/bin/python src/beats.py --id 2 --force`), without a log row.
2. **One song:** n8n "El Oído: Run song", from its Test run trigger (the song id is in the Test input node) or its webhook: POST `http://localhost:5678/webhook/el-oido/run` with the header `X-El-Oido-Secret` and `{"id": 2, "force": false, "from_step": null, "skip_cloud": false}`. n8n answers when the last step has finished: status done, skipped, failed (with the failed step and its last lines) or invalid.
3. **All songs:** n8n "El Oído: Run all" (Start trigger): lists the songs with audio (`run_step.py --songs`) and calls Run song for each, one at a time.

**Add a song** (practice app, the closed fold at the bottom of Song): saves the file and calls Run song. "Include cloud layers" starts unticked, so a new song runs with `skip_cloud` true (no MVSep credits); tick it before Run to include them. Retry repeats the run with the same choice.

**Edit choreo** (practice app, the closed fold under Choreo notes in Song): add, edit and drop a choreo idea for the open song, saved straight to the Airtable Choreo table (Idea, Song, Bar, Count, Move idea, Status, Play). "Use current spot" fills Bar and Count from where the music is; both stay editable. Drop sets Status "dropped": the idea is hidden in the app and stays in Airtable (set another Status there to bring it back). API calls: about 1 per save or drop (1 more for a song's first save after the app starts); the free plan has 1,000 a month. Without `AIRTABLE_TOKEN` nothing is saved. Ideas typed in Airtable show in the fold after `src/patterns.py` runs again.

## Your fixes win
Re-runs always use your fixes over the guesses.

| Fix | What you write | Read by |
|---|---|---|
| `data/layer_review.csv` | keep or drop per layer (song_id, layer, source, rating, note, lane) | `src/layers.py`; without a row, the defaults in `specs/EO-05.md` |
| `data/events_review.csv` | wrong or missed events (song_id, event_id, time, type, verdict, note) | `src/events.py`, `src/song_map.py` |
| `data/sections_review.csv` | ok or fix per section (fix_label, fix_start_bar) | `src/sections.py`, `src/song_map.py` |
| `data/one_fixes.csv` | taps and shifts of the "1" (song_id, kind, value, at) | `src/beats.py` |
| Airtable Notes (Songs and Moments) | your notes | `src/song_map.py` reads them into NN_map.json and never overwrites them; a new Note reaches the map only when the map step re-runs (`from_step` map or `--force`) |

After a fix, re-run from that step on: `--from-step` with run_step.py, or `from_step` in the webhook.

**Tap page:** `.venv/bin/python src/tap_one.py`, then http://localhost:7862 on the laptop. Unsure songs come first. Tap at least 4 times on the "1"; Save writes the taps to `data/one_fixes.csv`, re-runs beats.py and calls Run song with `"from_step": "events"` (needs `N8N_WEBHOOK_URL`; sends the header when `N8N_WEBHOOK_SECRET` is set).

## n8n
- Run n8n on your Mac: n8n Cloud has no Execute Command node.
- Start it with `NODES_EXCLUDE="[]" n8n start` (else the Execute Command nodes show as "?") and open http://localhost:5678.
- Import both files (Workflows, Import from File): `n8n/el_oido_run_song.json` and `n8n/el_oido_run_all.json`.
- Do not commit an export from n8n; the files in n8n/ are clean templates (an export carries your folder path and credential ids).
- Set `REPO_PATH` (the full path of your el-oido folder) in the Settings node of both workflows.
- Make a Header Auth credential: Name `X-El-Oido-Secret`, Value = your `N8N_WEBHOOK_SECRET`. Copy the value with `printf %s "$N8N_WEBHOOK_SECRET" | pbcopy` (prints nothing) and paste it. Pick the credential in Run song's Webhook node.
- In Run all, node Run song: pick "El Oído: Run song" from the list (its inputs id, force, from_step and skip_cloud show up) and map `id` into its id input.
- Publish Run song.
- If the secret is rejected: make a new Header Auth credential, pick it in the Webhook node and re-publish Run song (editing a credential does not enable Publish).
- Notebooks never start, call or test n8n.

## Airtable (optional)
- A base with two tables, Songs and Moments; the fields are in `specs/EO-08.md`. `src/song_map.py` writes these field names: Songs: Song, ID, Title, Artist, BPM, Length, First vocal, Mambo at, Breaks, Status, 1 confirmed, Play, Last built, plus your Notes. Moments: Moment, Key, Song ID, Song (link to Songs), Time, Bar, Count, Type, Detail, Strength, Lanes, Play, plus your Notes.
- The table ids sit at the top of `src/song_map.py` (SONGS_TABLE, MOMENTS_TABLE); a new base has its own ids.
- Personal access token with the scopes data.records:read, data.records:write and schema.bases:read, and access to your base. Put it in `AIRTABLE_TOKEN`, the base id in `AIRTABLE_BASE_ID`.
- Free plan limits: 1,000 records per base and 1,000 API calls per month. So song_map.py writes at most 15 Moments per song, and only when the rows changed (hash in `data/airtable_sync.csv`) or with `--force`.
- The Notes fields are yours: they are read into the map and never overwritten; an old Moment with a note is kept.

## The look (practice/ui)
Preview with sample data for song #2: `.venv/bin/python practice/ui/preview.py`, then http://localhost:7861 (phone on the same Wi-Fi: http://your-laptop.local:7861; no password, preview only, close it after).

- Flowing layer lanes (about 4 bars of 8 counts on screen, fixed playhead) with Solo and Mute per layer.
- Each Solo/Mute mix is made once and saved in `stems/NN/mixes/`.
- Player with 0.75x speed, Loop 8 (repeats the current 8 counts), -4x8 and -2x8 (jump back four or two 8-counts, landing on a "1").
- Count card with Hide/Show.
- Moments start on the "1" one 8-count before the moment's own 8-count (`components.lead_in`, the same start as the Airtable play links).

The song map fields the UI reads (the data contract) are in [practice/ui/README.md](practice/ui/README.md).

## Ports
| What | Port | Set in |
|---|---|---|
| n8n | 5678 | n8n default; `N8N_WEBHOOK_URL` in `.env.example` |
| Practice app | 7860 | `APP_BASE_URL` in `.env.example` |
| UI preview | 7861 | `practice/ui/preview.py` |
| Tap page | 7862 | `src/tap_one.py` |

## Folders
```
specs/            one spec per card
notebooks/        one task notebook per card
src/              one step per file: split_local, split_cloud, layers, beats, events, sections, song_map, lyrics; run_step (runs and logs one step); songs (song list, add_song); tap_one (tap page)
n8n/              el_oido_run_song.json, el_oido_run_all.json (no credentials)
data/             songs.csv, review files, logs
data/results/     NN_layers, NN_beats, NN_events, NN_sections (.json), NN_map.md; NN_map.json stays local
practice/         practice app (EO-11)
practice/ui/      the look: theme, components, mixer, preview, sample map, README (data contract)
brand/            logo.png (512 px), favicon.png (64 px)
audio/            your songs (git-ignored)
stems/NN/         local/ and cloud/ layers, mixes/ (saved Solo/Mute mixes), git-ignored
secrets/          private files (git-ignored)
.claude/          subagents, guard hook, settings
```

## Local only (git-ignored)
`.env`, `audio/`, `stems/`, `secrets/` (except .gitkeep), `.venv/`, data/results/NN_map.json (holds play links and your Notes), data/results/NN_lyrics.json (copyrighted words), `data/run_log.csv`, `data/airtable_sync.csv`, `data/cloud_log.csv`, `data/file_check.csv`, `data/rename_log.csv` and the notebook backups in `data/_backup/`. The full list is in `.gitignore`.
