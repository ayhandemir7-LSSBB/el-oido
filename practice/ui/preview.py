"""Preview of the El Oído look with sample data (song #2). Not the app: EO-11 builds practice/app.py.

Run from the repo root:  .venv/bin/python practice/ui/preview.py
Laptop: http://localhost:7861   Phone (same Wi-Fi): http://<your-laptop>.local:7861
The player plays your own file audio/02 - ... if it is there; without it the screens still show.
Mute and solo mix your own layers from stems/02/local/ (EO-04); each mix is saved in stems/02/mixes/.
"""
import json
import sys
from pathlib import Path

import gradio as gr

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))          # so "ui" imports as a package, like in app.py
from ui import components as ui, mixer, theme

song = json.loads((HERE / "sample_map_02.json").read_text())
audio_file = next((p for p in sorted((ROOT / "audio").glob("02 - *")) if p.is_file()), None)
audio_url = ui.file_url(audio_file) if audio_file else ""
logo = ui.file_url(ROOT / "brand" / "logo.png") if (ROOT / "brand" / "logo.png").exists() else ""
moment = next(e for e in song["events"] if e["type"] == "mambo")      # the sample question
choices = ["break", "mambo", "coro", "hit"]
# Placeholder lines only (never real lyrics here: the repo is public). The app reads data/results/NN_lyrics.json.
lyrics = {"lines": [{"start": 60.0 + 4 * i, "end": 63.0 + 4 * i, "text": f"Línea de ejemplo número {i + 1}",
                     "en": f"Sample line number {i + 1}"} for i in range(20)]}


def mix_layers(req):
    # Called from the lanes when a mute or solo changes, with {"song": id, "lanes": [...]}: returns the audio address
    path = mixer.make_mix(ROOT, song, req["lanes"])     # the preview has one song; the app picks it by req["song"]
    return ui.file_url(path) if path else audio_url


def on_shift(evt: gr.EventData):
    # The app saves the shift and calls the webhook; the preview only shows what arrived
    return f"Shift received: {evt.delta:+d} beat. The app will save it and rebuild the song."


def on_answer(evt: gr.EventData):
    return (ui.answers_html(choices, picked=evt.choice, correct=moment["type"]),
            ui.practice_player_html(song, moment, audio_url, revealed=True))


with gr.Blocks(title="El Oído preview") as demo:
    with gr.Tabs():
        with gr.Tab("Song"):
            ui.make_static(ui.header_html(logo, "El Oído", ui.chip("sample data", "soft")))
            ui.make_static(ui.song_title_html(song))
            # Two columns on a laptop, one under the other on a phone (each column needs 420 px)
            with gr.Row(equal_height=False):
                with gr.Column(scale=3, min_width=420, elem_classes="eo-main"):
                    ui.make_lanes(song, t=66.0, mix_layers=mix_layers)
                    ui.make_player(song, audio_url, t=66.0)
                    ui.make_lyrics(lyrics, t=66.0)
                    ui.make_overview(song, t=66.0)
                    count = ui.make_count(song, t=66.0)
                    shift_note = gr.Markdown()
                with gr.Column(scale=2, min_width=420, elem_classes="eo-side"):
                    ui.make_moments(song)
                    ui.make_lyrics(None)          # the empty state, as a song without lyrics shows it
            count.click(on_shift, outputs=shift_note)
        with gr.Tab("Practice", elem_classes="eo-narrow"):
            ui.make_static(ui.practice_header_html(logo, 3, 10))
            ui.make_static(ui.question_html(song, moment))
            ui.make_stop(song, moment)
            player = ui.make_practice_player(song, moment, audio_url)
            ui.make_static(ui.score_html(4, 7, 9, [17, 33, 41]))
            answers = ui.make_answers(choices)
            answers.click(on_answer, outputs=[answers, player])
        with gr.Tab("Draw"):
            gr.Markdown("Theme only for now: plain Gradio parts in the El Oído colours.")
            gr.Button("Draw a song", variant="primary")
            gr.Textbox(label="Notes", placeholder="Type a note")

if __name__ == "__main__":
    folders = [str(ROOT / "audio"), str(ROOT / "brand"), str(ROOT / "stems")]
    favicon = ROOT / "brand" / "favicon.png"
    demo.launch(server_name="0.0.0.0", server_port=7861, allowed_paths=folders,
                favicon_path=str(favicon) if favicon.exists() else None, **theme.LAUNCH)
