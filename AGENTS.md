# AGENTS.md: El Oído

## What this is
Personal app to learn the 54 songs of the Salsanama musicality competition by ear: layers per song, beats and the "1" (On2 counts), breaks and hits, sections, a song map, patterns across songs, and a practice app used on the phone at home. Owner: Ayhan. Cards live in `board.md`, one spec per card in `specs/`.

## Stack
Python 3.12 (`.venv`) in VS Code notebooks · Demucs (`htdemucs_6s`) · audio-separator (karaoke, DrumSep) · MVSep API (cloud layers, optional) · librosa · pandas · Airtable (song maps, optional) · Gradio (practice app) · n8n self-hosted with npm (Execute Command on)

## Run commands
- Python: `.venv/bin/python`
- One step for one song: `.venv/bin/python src/<step>.py --id 2 [--force]`
- One step with a log row (what n8n runs): `.venv/bin/python src/run_step.py <step> --id 2 [--force] [--from-step S] [--skip-cloud]`; steps local, cloud, layers, beats, events, sections, map; one row per call in `data/run_log.csv`
- n8n: `NODES_EXCLUDE="[]" n8n start`, then http://localhost:5678
- Practice app: `.venv/bin/python practice/app.py` (EO-11, port 7860)
- Tap page: `.venv/bin/python src/tap_one.py`, then http://localhost:7862
- UI preview: `.venv/bin/python practice/ui/preview.py`, then http://localhost:7861

## Repo map
```
specs/            one spec per card (read yours first)
notebooks/        one task notebook per card
src/              one step per file: split_local, split_cloud, layers, beats, events, sections, song_map; run_step (runs and logs one step); songs (song list, add_song); tap_one (tap page)
n8n/              el_oido_run_song.json, el_oido_run_all.json (no credentials)
data/             songs.csv, review files, logs
data/results/     NN_layers, NN_beats, NN_events, NN_sections (.json), NN_map.md; NN_map.json stays local
practice/         practice app (EO-11)
practice/ui/      the look: theme, components, mixer, preview, sample map, README (data contract)
brand/            logo.png and favicon.png (final logo, D10; keep these paths)
audio/            your songs (git-ignored)
stems/NN/         local/ and cloud/ layers, mixes/ (saved Solo/Mute mixes), git-ignored
secrets/          private files (git-ignored, off limits)
.claude/          subagents, guard hook, settings
```

## How we work
1. Ayhan names the card. Read this file and `specs/<card>.md` first. Read only the files the spec names.
2. Set the card to In progress in `board.md` and add a line to the comm log.
3. Deliver ONE task notebook: `notebooks/<card>_<short_name>.ipynb`. Cells, in order: check folder · back up files you will change · create (write repo files with `%%writefile`) · verify (every "Done when" item prints PASS or FAIL) · prove existing behaviour is unchanged when touching working code · undo · print the git commands (never run them).
4. Ayhan runs the notebook. Do not run its write cells unless he asks.
5. Ask the `reviewer` subagent to check the notebook against the spec, then set the card to Review with a 3-line report in the comm log: what changed, risks, open questions.
6. Only Ayhan sets Approved and Done.

## Pipeline rules
- Every pipeline step runs for ONE song id (`--id N`), skips songs already done (prints SKIP), and redoes with `--force`. EO-10 patterns is the one cross-song step.
- The n8n webhook takes `{"id": N, "force": false, "from_step": null, "skip_cloud": false}`; `from_step` re-runs from that step on (used after the "1" changes; one of `local`, `cloud`, `layers`, `beats`, `events`, `sections`, `map`); `skip_cloud` skips the cloud layers. Webhook calls send the header `X-El-Oido-Secret` with `N8N_WEBHOOK_SECRET`.
- New songs come in through `src/songs.py` `add_song()`.
- Analysis uses the layers chosen by `src/layers.py`: Ayhan's rating in `data/layer_review.csv` first, else the defaults in specs/EO-05.md.
- Ayhan's fixes always win over guesses on re-runs (review CSVs, shift of the "1", Airtable Notes fields, Choreo table).
- One song failing never stops the others; print a clear message.

## n8n rule
- Ayhan runs n8n in his own window. Notebooks never start, call or test n8n.
- For n8n, a notebook only writes the workflow JSON into `n8n/` for Ayhan to import, and checks the file itself (valid JSON, expected nodes, no credentials or personal paths).
- App code may call the webhook at runtime. Notebook checks for that code use a fake request function; the real end-to-end test is a manual check by Ayhan, listed in the spec.

## Portability rules
1. No personal settings in code. Everything personal lives in `.env` (see `.env.example`).
2. Play links are built from `APP_BASE_URL`.
3. Every user brings their own music and accounts. Audio, layers and clips never go in git.
4. Optional parts switch off cleanly: no `MVSEP_API_KEY` means cloud layers SKIP; no `AIRTABLE_TOKEN` means maps stay files only.
5. Detect the device (mps, cuda, cpu). Never hard-code one.
6. Paths are relative to the repo root. n8n exports hold no credentials; `REPO_PATH` is set once at the top.

## Code style
- Beginner-friendly, few lines, `#` comments. Smallest change that meets the spec. No extra features, files or options.
- Settings from `.env` with python-dotenv.
- Label numbers as measured, estimate or guess. Never invent results.

## Definition of done
Every "Done when" check in the card's spec prints PASS; Ayhan's manual checks are recorded; the reviewer has checked the notebook against the spec; no secret appears in any output.

## Never do
- `git commit`, `push`, `reset`, `merge` (Ayhan does git)
- open, print or edit `.env` or anything in `secrets/`
- start, call or test n8n from a notebook
- put audio, stems or clips in git
- hard-delete audio, layers or results (move them to a `_removed/` folder)
- change files outside the card's scope, or files Ayhan excluded
- invent numbers, results or song facts
- use em dashes in docs
