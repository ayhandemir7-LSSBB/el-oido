# El Oído board

Status flow: To do → In progress → Review → Approved → Done.
Agents move a card up to Review. Only Ayhan sets Approved and Done.

| Card | Title | Day | Status | Notebook |
|---|---|---|---|---|
| EO-01 | Bootstrap repo | Tue 8 Dec | Approved | notebooks/EO-01_bootstrap.ipynb |
| EO-02 | Install tools | Tue 8 Dec | Approved | notebooks/EO-02_install.ipynb |
| EO-03 | Song list + file check | Tue 8 Dec | Approved | notebooks/EO-03_songs.ipynb |
| EO-04 | Local layers | Wed 9 Dec | Approved | notebooks/EO-04_local_layers.ipynb |
| EO-04b | Cloud layers (MVSep) | Wed 9 Dec | Approved | notebooks/EO-04b_cloud_layers.ipynb |
| EO-05 | Beats and the "1" | Wed 9 Dec | Approved | notebooks/EO-05_beats.ipynb |
| EO-06 | Breaks and hits | Thu 10 Dec | To do | notebooks/EO-06_events.ipynb |
| EO-07 | Sections and who leads | Thu 10 Dec | To do | notebooks/EO-07_sections.ipynb |
| EO-08 | Song map | Thu 10 Dec | To do | notebooks/EO-08_song_map.ipynb |
| EO-09 | n8n workflows (files to import) | Fri 11 Dec | To do | notebooks/EO-09_n8n_workflows.ipynb |
| EO-10 | Patterns + choreo notes | Fri 11 Dec | To do | notebooks/EO-10_patterns.ipynb |
| EO-11 | Practice mode | Fri 11 Dec | To do | notebooks/EO-11_practice.ipynb |
| EO-12 | Add a song from the app | Sat 12 Dec or later | To do | notebooks/EO-12_add_song.ipynb |
| CHG-01 | n8n out of notebooks | Tue 8 Dec | Approved | notebooks/CHG-01_n8n_rule.ipynb |
| CHG-02 | Layer choice for new songs (spec edits) | Tue 8 Dec | Approved | notebooks/CHG-02_layer_rule.ipynb |

Pilot songs: #2 Yo Vine Pa' Ver, #18 Mi Música, #49 Timbalero.

## Comm log
Newest at the bottom. Format: `YYYY-MM-DD · card · who · message`

- 2026-12-08 · EO-01 · Claude (chat) · Specs agreed in chat; bootstrap notebook written in chat. Ayhan runs it.
- 2026-12-08 · EO-02 · Claude Code · Review: notebooks/EO-02_install.ipynb written (builder) and checked (reviewer), small fixes applied. Risk: plain audio-separator may lack onnxruntime, so its import check can FAIL. Open: change it to audio-separator[cpu]? .venv not seen in repo root.
- 2026-12-08 · CHG-01 · Claude Code · Review: notebooks/CHG-01_n8n_rule.ipynb written (builder) and checked (reviewer). New n8n rule in AGENTS.md; EO-02, EO-05, EO-09, EO-11, EO-12 specs and EO-02 notebook updated.
- 2026-12-08 · EO-01 · Claude Code · Ayhan reviewed EO-01 and set it to Approved (recorded on his word).
- 2026-12-08 · EO-03 · Claude Code · Review: notebooks/EO-03_songs.ipynb written (builder), checked (reviewer, no must-fix), m4a length check added; spec updated (no flags, sure-only renames, undo(), Done when 7). Ayhan: accept .mp4 (added); read-only preview: the 3 pilot .mp4 files match SURE (#2, #18, #49, within 1.2 s). Risk: #18 name score is exactly 0.9. Ayhan: file_check.csv and rename_log.csv stay out of git (not in the printed git add; not git-ignored yet).
- 2026-12-08 · plan · Claude Code · Note: run EO-04 to EO-08 on the 3 pilot songs (#2, #18, #49) first; the full 54-song layer run is a background job, not a card deadline. EO-05 (the "1") may spill into Thu morning; EO-08 may slip to Fri.
- 2026-12-08 · EO-03 · Claude Code · Small change on Ayhan's word: data/file_check.csv and data/rename_log.csv added to .gitignore.
- 2026-12-08 · EO-03 · Claude Code · Ayhan ran notebooks/EO-03_songs.ipynb: all checks PASS; committed (on his word).
- 2026-12-08 · EO-02, EO-03 · Claude Code · Ayhan set EO-02 and EO-03 to Approved (recorded on his word).
- 2026-12-08 · CHG-01 · Claude Code · Ayhan set CHG-01 to Approved (recorded on his word).
- 2026-12-08 · EO-04 · Claude Code · Review: src/split_local.py and notebooks/EO-04_local_layers.ipynb written (builder), checked (reviewer: PASS, no must-fix). Not run yet. Ayhan: should-fix 1 to 4 applied (lead accepts "vocals" or "karaoke"; git cell fails if audio is saved in the notebook; check 1 needs every printed DrumSep part; --force check needs "DONE song 2"; should-fix 5: notebook ids matched as numbers, empty ids skipped, missing pilot audio gives FAIL not a crash; kernel check fixed to use sys.prefix, it gave a false FAIL). Risks: karaoke output names still unconfirmed; clear outputs before git add; first run downloads models to stems/_models/. Ayhan: stems/_models/ is fine; data/_backup/ added to .gitignore.
- 2026-12-08 · EO-04 · Claude Code · Fix after #2 review: cause measured: #2 is hard-panned stereo (L/R correlation -0.01), so the karaoke model returned an empty lead and Demucs (6s and 4-stem) lost the bass; mapping and stem names were correct. split_local.py now uses a mono mix when L/R correlation < 0.2 (guess); new check 7 (no silent layer, no copies). Re-ran #2, #18, #49 with --force: checks 1, 2, 7 PASS; #2 lead -8 dB, coro -14 dB, bass -14 dB vs mix (measured). Still Review; Ayhan to re-listen and rate #2. Checks 1 and 5 now work after a SKIP run (check 1 needs the 6 DrumSep parts; check 5 uses real runs incl. the --force run of #2).
- 2026-12-08 · EO-04 · Claude Code · Ayhan ran notebooks/EO-04_local_layers.ipynb: all checks PASS, #2 layers rated (11 keep, 3 drop); committed; EO-04 set to Approved (recorded on his word).
- 2026-12-08 · EO-04b · Claude Code · In progress: builder writes src/split_cloud.py and notebooks/EO-04b_cloud_layers.ipynb; render_ids read from the public MVSep algorithm list.
- 2026-12-08 · EO-04b · Claude Code · Review: src/split_cloud.py and notebooks/EO-04b_cloud_layers.ipynb written (builder), checked (reviewer: 1 must-fix, 3 should-fix, all applied: key check now runs first, also before --force moves anything; model lookup inside the per-layer try; mkdir before moving an old test copy; newline guard before adding rating rows). Spec records the 7 models (exact names with suffix, render_ids 107, 108, 65, 29, 94, 95, 105; price_coefficient 1 each); .gitignore adds data/cloud_log.csv. Not run with the real key; dry test with fake API functions PASS. Ayhan: test copy in stems/_test/eo04b_cloud_02/ (undo moves only that) and a daily limit as a normal layer error are fine.
- 2026-12-08 · EO-04b · Claude Code · Risks: the keys of the result-file entries are not documented, so the instrument file is matched by its label (first real run prints the keys); the upload size limit for a full FLAC is unknown; error rows log no credits (unknown if failed jobs are charged); check 4b sends a made-up token to the real API.
- 2026-12-08 · EO-04b · Claude Code · Open: a re-run now calls the key check even when all 7 layers exist (card says key check first); 3 pilots x 7 jobs = 21 separations, within the free 50 a day (spec note, not in the API docs).
- 2026-12-08 · EO-04b · Claude Code · Ayhan ran notebooks/EO-04b_cloud_layers.ipynb: all checks PASS, pilots #2, #18, #49 have 7 of 7 cloud layers; committed; EO-04b set to Approved (recorded on his word). Measured on the run: MVSep file entry keys are bytes, download, image, peaks, size, type, url; an invalid token gives HTTP 400 (not 401); credits left stayed 0 on the free account during all 21 jobs, so the credit numbers are an estimate of paid cost only; #49 piano (8.3 min song) took the longest, within the 30 min limit.
- 2026-12-08 · EO-04b · Claude Code · Push refused: commit 7ecfb93 held the notebook with the 14 audio players saved (170 MB, GitHub limit 100 MB). Outputs cleared (41 KB). Cause: the git cell's audio check also matched its own code, so it always FAILed and was easy to ignore; it now looks only in saved outputs (PASS on the cleared file, FAIL on the 170 MB one). Ayhan: notebooks stay in git. The same check in EO-04's notebook may have the same flaw (not changed).
- 2026-12-08 · CHG-02 · Claude Code · In progress: builder writes notebooks/CHG-02_layer_rule.ipynb (spec edits EO-05 to EO-08, EO-11, EO-12, one AGENTS.md line); no MVSep or n8n calls.
- 2026-12-08 · CHG-02 · reviewer · OK
- 2026-12-08 · CHG-02 · Claude Code · Review: notebooks/CHG-02_layer_rule.ipynb written (builder), checked (reviewer: OK, no must-fix). Run on a copy: 5 of 5 PASS, re-run SKIPs and passes. When Ayhan runs it: EO-05 gets "Layer choice (src/layers.py)" and Done when 8 to 12 (card a to e); EO-06, EO-07, EO-08, EO-11, EO-12 edited as the card says; one AGENTS.md line swapped. Not run in the repo yet.
- 2026-12-08 · CHG-02 · Claude Code · Risks: edits are exact text swaps, so any change to these specs before the run makes cell 3 print FAIL (run undo); check 5 passes on the In progress line alone; check 1 searches key phrases only, not every EO-05 line.
- 2026-12-08 · CHG-02 · Claude Code · Open: builder fits (reviewer OK): layers file added to EO-08 Input, layer_flags.csv to EO-11 Input, EO-11 "plain Gradio" sentence replaced by "restyling (the look comes from practice/ui)". Old rule text left: EO-05 Input still says "kept layers"; specs/EO-04.md still says "Analysis uses only `keep` layers" (off limits here). EO-11 names brand/favicon.png twice.
- 2026-12-08 · CHG-02 · Claude Code · Ayhan ran notebooks/CHG-02_layer_rule.ipynb: all checks PASS; committed; CHG-02 set to Approved (recorded on his word).
- 2026-12-08 · EO-05 · Claude Code · In progress: builder writes src/layers.py, src/beats.py, src/tap_one.py and notebooks/EO-05_beats.ipynb; no n8n or MVSep calls.
- 2026-12-08 · EO-05 · reviewer · Fixes: 1 (must-fix) cell eo05-16 opens the tap page with the default real_post, so a tap saved from the notebook calls n8n; pass a no-op post there, or tell Ayhan to run src/tap_one.py in his own terminal for the manual check. 2 (should-fix) undo restores board.md from the backup and drops later comm log lines; leave board.md out of undo. 3 (should-fix) running cell 2 again after cell 6 backs up the review CSV with the lane column already in it, so undo no longer removes the lane; skip that backup when the lane column is already there.
- 2026-12-08 · EO-05 · Claude Code · Review: notebooks/EO-05_beats.ipynb written (builder), checked (reviewer: 1 must-fix, 2 should-fix, all applied: the tap page in the notebook gets a post function that never calls n8n (the manual n8n check runs src/tap_one.py in a terminal); undo no longer restores board.md; the review CSV backup is taken once, before the lane column, and the lane check and undo use it). Ayhan's word: check 9 tests #18 cloud ratings and #18 local + #49 defaults; lane column added to data/layer_review.csv by the notebook (#2 other = vibes only). "1" guess: 8 positions scored from section changes, singer entries, timbal roll ends and bass + congas tumbao on 4 and 8 (WEIGHTS all 1.0, guess); UNSURE_BELOW = 0.15 (guess). Tested on synthetic audio in a scratch copy only; not run on real songs.
- 2026-12-08 · EO-05 · Claude Code · Risks: the guess is proven on synthetic audio only; 1 vs 5 rests on entries and rolls (tumbao cannot split them); bass = bass + guitar needs pyin to measure #2 guitar under 150 Hz; the space bar and play-from-bar JavaScript were never tried in a browser; beats JSON holds counts 1 to 8 and only the click file marks 2 and 6.
- 2026-12-08 · EO-05 · Claude Code · Open: should the webhook send N8N_WEBHOOK_SECRET, and under which header (EO-09)? Should cloud layers still default to keep, now that the #2 and #18 ratings drop bells, percussion and woodwind? Builder choices: one tap row per tap (spacing fixes half or double speed); kept kit_kick/ride/crash go to a drums lane; undo moves to data/_removed/ and stems/_removed/.
- 2026-12-08 · EO-05 · Claude Code · Ayhan answered the open questions: no N8N_WEBHOOK_SECRET for now (tap page sends none); cloud layers keep the default keep. No code change needed; card stays in Review.
- 2026-12-08 · EO-05 · Claude Code · Ayhan ran notebooks/EO-05_beats.ipynb: all checks PASS, click files checked; committed (bef1512, notebook without audio, 76 KB); EO-05 set to Approved (recorded on his word). The working copy of the notebook now holds the audio players again (31 MB): clear outputs, do not commit it.
