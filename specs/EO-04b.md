# EO-04b Cloud layers (MVSep)

- **Goal:** layers 10 to 15 for each song through the MVSep API.
- **Input:** song id; `MVSEP_API_KEY` in `.env` (created by Ayhan). No key: the step prints SKIP and the pipeline continues.
- **Runs (one job each):** Brass, Woodwind, Violin, Piano, Congas, Bells, Percussion. Model ids sit in a list at the top of the script and are checked against MVSep's model list before the first run.
- **Output:** `src/split_cloud.py --id N [--force]`; files in `stems/NN/cloud/`; `data/cloud_log.csv` (song, model, status, credits).
- **Notebook:** `notebooks/EO-04b_cloud_layers.ipynb`. Cells: check folder and key · write script · run on the pilots (free account) · checks · listening cell · cost estimate for all songs · undo · print git commands.
- **Done when (each prints PASS or FAIL):**
  1. each pilot song has all 7 cloud files, none empty, each within 1 s of the song length
  2. the log has one row per job
  3. a second run skips finished layers
  4. an API error or the daily limit gives a clear message; other layers continue; nothing is lost
  5. the API key never appears in output
  6. Ayhan rates each cloud layer of #2 and #18 keep / drop in `data/layer_review.csv`
  7. prints the credits needed for all songs, from the real file lengths
  8. with no key set, the step prints SKIP and exits cleanly
- **Not in scope:** buying credits (Ayhan decides after the pilots), analysis.
- **Notes (checked 8 Dec 2026):** free account allows 50 separations a day and files up to 10 min; standard models use 1 credit per full minute; estimate for 54 songs about 1,694 credits.
- **Choices (build, 8 Dec 2026):**
  - Models, from MVSep's public list (`/api/app/algorithms`); options are each model's default; price_coefficient 1 for all 7:

    | layer | exact MVSep name | render_id | options |
    |---|---|---|---|
    | brass | MVSep Brass (brass, other) | 107 | add_opt1=0 (extract directly from mixture) |
    | woodwind | MVSep Woodwind (woodwind, other) | 108 | add_opt1=0 (extract directly from mixture) |
    | violin | MVSep Violin (violin, other) | 65 | none |
    | piano | MVSep Piano (piano, other) | 29 | add_opt1=5 (BS Roformer SW) |
    | congas | MVSep Congas (congas , other) | 94 | none (the space before the comma is MVSep's) |
    | bells | MVSep Bells (bells, other) | 95 | none |
    | percussion | MVSep Percussion (percussion, other) | 105 | none |
  - Before the first job the script reloads the list; a missing render_id or a changed name stops the run with the closest names.
  - Upload: a FLAC copy of the EO-04 input; a mono mix when the stereo correlation is below `MONO_BELOW` (same rule as EO-04).
  - Jobs: one at a time, output_format 0 (MP3), status every 10 s, give up after 30 min. Only the instrument file is kept as `stems/NN/cloud/<layer>.mp3`, never "other". Downloads go to a `.part` file first.
  - Skip and force: a layer with an mp3 larger than 0 bytes prints SKIP; `--force` first moves the old folder to `stems/NN/_removed/cloud_<time>/`.
  - Log `data/cloud_log.csv` (git-ignored), one row per job: time, song, layer, model, render_id, status (done or error), credits, message. Credits = max(1, floor(song seconds x price_coefficient / 60)), an estimate; empty on error rows.
  - Errors (HTTP 400/401, failed job, daily limit, timeout, network) print `ERROR song N <layer>: <reason>`, are logged, and the next layer runs; exit code 1 if any layer failed. The key is replaced by *** in all error text.
  - The API docs list no daily limit; a limit message is handled like any other layer error.
  - Ratings: `data/layer_review.csv` rows use source=cloud (piano also exists as local).
