# El Oído board

Status flow: To do → In progress → Review → Approved → Done.
Agents move a card up to Review. Only Ayhan sets Approved and Done.

| Card | Title | Day | Status | Notebook |
|---|---|---|---|---|
| EO-01 | Bootstrap repo | Tue 8 Dec | Approved | notebooks/EO-01_bootstrap.ipynb |
| EO-02 | Install tools | Tue 8 Dec | Review | notebooks/EO-02_install.ipynb |
| EO-03 | Song list + file check | Tue 8 Dec | Review | notebooks/EO-03_songs.ipynb |
| EO-04 | Local layers | Wed 9 Dec | To do | notebooks/EO-04_local_layers.ipynb |
| EO-04b | Cloud layers (MVSep) | Wed 9 Dec | To do | notebooks/EO-04b_cloud_layers.ipynb |
| EO-05 | Beats and the "1" | Wed 9 Dec | To do | notebooks/EO-05_beats.ipynb |
| EO-06 | Breaks and hits | Thu 10 Dec | To do | notebooks/EO-06_events.ipynb |
| EO-07 | Sections and who leads | Thu 10 Dec | To do | notebooks/EO-07_sections.ipynb |
| EO-08 | Song map | Thu 10 Dec | To do | notebooks/EO-08_song_map.ipynb |
| EO-09 | n8n workflows (files to import) | Fri 11 Dec | To do | notebooks/EO-09_n8n_workflows.ipynb |
| EO-10 | Patterns + choreo notes | Fri 11 Dec | To do | notebooks/EO-10_patterns.ipynb |
| EO-11 | Practice mode | Fri 11 Dec | To do | notebooks/EO-11_practice.ipynb |
| EO-12 | Add a song from the app | Sat 12 Dec or later | To do | notebooks/EO-12_add_song.ipynb |
| CHG-01 | n8n out of notebooks | Tue 8 Dec | Review | notebooks/CHG-01_n8n_rule.ipynb |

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
