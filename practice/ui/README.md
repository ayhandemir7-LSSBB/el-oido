# practice/ui: the El Oído look

Design C from the design canvas (locked 8 Dec 2026, decision D13): B's warm cream background, forest green accent, one colour per layer, section colours that rise with the energy of the song.

| File | What it holds |
|---|---|
| `theme.py` | Colours, fonts, Gradio theme and CSS. `demo.launch(**theme.LAUNCH, ...)` (Gradio 6 takes theme and css in `launch()`) |
| `components.py` | One `*_html(...)` function per design piece (plain HTML, easy to check) and one `make_*(...)` function that wraps it in `gr.HTML` with its JavaScript |
| `mixer.py` | Mute and solo: `make_mix(root, song, lanes)` mixes the chosen lanes with ffmpeg and saves each mix once in `stems/NN/mixes/` |
| `preview.py` | The two designed screens with sample data, to look at on the laptop and the phone |
| `sample_map_02.json` | Sample song map for #2: layer spans measured from the reviewed layers; beat grid, first "1", sections and events are guesses. Not analysis results |

## Preview
```
.venv/bin/python practice/ui/preview.py
```
Laptop: http://localhost:7861 · Phone on the same Wi-Fi: http://your-laptop.local:7861 (no password: preview only, close it after). The player uses your own `audio/02 - ...` file if it is there; mute and solo use your layers in `stems/02/local/` (EO-04).

## Use in practice/app.py (EO-11)
```python
from ui import components as ui, theme     # app.py runs from practice/, so "ui" is importable

with gr.Blocks(title="El Oído") as demo:
    with gr.Tab("Song"):
        ui.make_static(ui.header_html(logo_url, "El Oído"))
        title = ui.make_static(ui.song_title_html(song))
        with gr.Row(equal_height=False):        # two columns on a laptop, stacked on a phone
            with gr.Column(scale=3, min_width=420, elem_classes="eo-main"):
                lanes = ui.make_lanes(song, t, mix_layers=mix_layers)   # Solo and Mute columns beside the lanes
                player = ui.make_player(song, ui.file_url(audio_path), t)   # t from ?song=N&t=seconds
                lyrics = ui.make_lyrics(lyrics_json, t)   # data/results/NN_lyrics.json or None
                overview = ui.make_overview(song, t)    # the whole song in one picture; tap = play from that 8-count
                count = ui.make_count(song, t)
            with gr.Column(scale=2, min_width=420, elem_classes="eo-side"):
                moments = ui.make_moments(song)
        count.click(on_shift)        # def on_shift(evt: gr.EventData): evt.action == "shift", evt.delta is -1 or 1
    with gr.Tab("Practice", elem_classes="eo-narrow"):    # quiz screens stay phone-like (640 px) on a laptop
        ...
        answers = ui.make_answers(["break", "mambo", "coro", "hit"])
        answers.click(on_answer, outputs=[answers, practice_player])   # evt.choice is the picked type

def mix_layers(req):              # the browser calls it by this name, with {"song": id, "lanes": [...]}
    song = maps[req["song"]]
    path = mixer.make_mix(ROOT, song, req["lanes"])
    return ui.file_url(path) if path else ui.file_url(audio_path_of(song))   # None = all lanes on: original file

demo.launch(**theme.LAUNCH, allowed_paths=["audio", "brand", "stems"], auth=...)
```
To change song, return new HTML from the `*_html` functions, for example `ui.lanes_html(song)` for `lanes`. Do not restyle the components in app.py; change colours and sizes in `theme.py`.

## Song map fields the UI reads (EO-08 must deliver these)
| Field | Type | Notes |
|---|---|---|
| `id`, `title`, `artist` | int, str, str | |
| `duration` | float | seconds |
| `bpm` | float or null | null shows "BPM ?" |
| `one_confirmed` | bool | "1" confirmed or unsure chip |
| `beats` | list of float | every beat time in seconds (EO-05) |
| `one_beat` | int | index in `beats` of the first "1" (after any shift) |
| `sections` | list of `{name, start, end}` | names with a colour: intro, verse, montuno, mambo, solo, ending; others are sand. Neighbours with the same name are drawn as one block (`merged_sections`) |
| `layers` | `{lane: [[start, end], ...]}` | only kept layers; lane names with a colour: lead, coro, brass, congas, timbal, bass, piano, piano2, vibes, other, guitar, maracas, drums (bass = bass + guitar when guitar is bass-pitched, D14); up to 12 lanes |
| `levels` | `{lane: [0..1 per 8-count]}` | optional (EO-13): one level per 8-count from the first "1", 1 = the lane's own loud level, 0 = 18 dB or more under it. The lanes, song map and quiz grid draw a block per 8-count, darker when louder; under 0.15 is empty. Without it the on/off spans of `layers` are drawn |
| `events` | list of `{time, type, label, detail}` | types with a colour and icon: break, mambo, coro, hit; others use the accent |
| `mix_lanes` | list of lane names | the lanes that together make the whole song, each layer once (vocals = lead + coro, drums = its kit parts); these get a mute switch |
| `layer_files` | `{lane: [paths]}` | layer files per lane, relative to the repo root, e.g. `"bass": ["stems/02/local/bass.mp3", "stems/02/local/guitar.mp3"]`; every lane listed here gets S (solo) |

Bars and counts are worked out from `beats` and `one_beat`, so a shift of the "1" moves every bar number without other changes.

## How the pieces work in the browser
- The player sends an `eo-time` event while it plays; the lanes flow right to left under a fixed playhead and the count card follows.
- Lanes view: about 4 bars of 8 counts on screen, playhead a third from the left (more of what is coming than what is gone), a faint line on every "1". Change `WINDOW_BARS` and `PLAYHEAD` at the top of `components.py`.
- The song map (`make_overview`) shows the whole song: section blocks with their first bar, moments (rhythm break, coro in, mambo), big hits, one thin row per lane, a time ruler and a playhead that follows `eo-time`. A tap sends `eo-seek` to the "1" of the 8-count tapped.
- Lanes with `levels` show one block per 8-count, darker where the lane plays louder: bass, piano, congas and maracas play almost all song long in salsa (on/off spans are 85 to 98% full on #2), so the level is what shows the break, the fills and the mambo push.
- The lyrics card (`make_lyrics`) sits under the player: 5 lines at a time (1 before, the line sung now on a green band, 3 after), English bold with the Spanish in grey under it (Spanish only when there is no English). It follows `eo-time`; a line stays highlighted 1.5 s after it ends. A tap sends `eo-seek` to just before that line. `None` or no lines shows "No lyrics yet". Lyrics files are never in git.
- `make_spot()`: a "Use current spot" button that shows the player time and sends it to Python on tap (`evt.action == "spot"`, `evt.t`); `ui.bar_count(m, evt.t)` turns it into bar and count (EO-14 choreo form).
- On a laptop, each list in the side column (moments, standouts, choreo) scrolls inside its own 460 px box.
- Page width: on a phone the screen sets it; on a laptop up to 1180 px, with the Song tab in two columns that stack below 860 px. A tab with `elem_classes="eo-narrow"` stays 640 px. Do not put `.gradio-container` rules inside `@media`: Gradio rewrites them so they no longer match.
- While the player is scrolled out of view, a mini player (play or pause, time, −2×8) is pinned to the bottom of the screen, so the music can always be stopped. Only the player in the open tab shows it.
- A player in a hidden tab ignores `eo-seek` and `eo-mix`, so the Song tab and Draw can each have a player and a song map, and Solo or Mute on Song never changes the Draw player's song.
- The moments list sends `eo-seek`; the player starts on the "1" of the 8-count before the moment's own 8-count (8 to 15 counts to get ready; `LEAD_BARS` in `components.py`). Airtable play links (EO-08) should use the same start: `components.lead_in(song, t)`.
- −4×8 and −2×8 jump back four or two 8-counts, always landing on a "1".
- The count card has Hide / Show: folded, it is one line (no numbers, no shift buttons). The choice is kept in that browser (localStorage) and stays when the song changes.
- Mute and solo: the lanes call `mix_layers` in Python (a Gradio server function) and send `eo-mix`; a second (spare) player loads the mix while the music keeps playing, then takes over at the same point, speed and loop, with no gap. With any solo on, only the soloed lanes play. With all lanes on, the original file plays. A new mix takes a few seconds the first time (3 to 5 s measured on the test machine, likely less on the M5), then it is saved.
- Muted or soloed, you hear the separated layers added up, not the original recording: close, with a little leftover sound in some layers.
- Nothing autoplays: iPhone Safari needs a tap, and every play button is one.
- A phone in dark mode still shows the light design (the dark theme values are set to the light ones).

## Not in this pass
- Name that song, Flash cards, Draw and Tap the "1" use the theme only (plain Gradio parts in the El Oído colours).
- The bottom nav from the design is Gradio's tab bar at the top, styled as a segmented control.
- Logo: `brand/logo.png` as it is; the new logo swap is its own small card.
- Cloud layers (EO-04b) were separated from the full song, so they overlap the local ones: put them in `layer_files` (solo works) but not in `mix_lanes` (muting them would not remove them from the song).
