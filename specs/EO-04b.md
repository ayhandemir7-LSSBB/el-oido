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
