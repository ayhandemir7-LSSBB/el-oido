"""EO-05 tap page: Ayhan taps the "1" of a song; the tap is saved, beats.py re-runs, then n8n rebuilds the later steps.

Run:  .venv/bin/python src/tap_one.py   then open http://localhost:7862
"""
import csv
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import gradio as gr
import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "practice"))
import beats as bt
from songs import load_songs
from split_local import find_audio
from ui import components as ui, theme

load_dotenv(ROOT / ".env")
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "").strip()
PORT = 7862
MIN_TAPS = 4
FIXES_HEADER = ["song_id", "kind", "value", "at"]


def real_post(url, payload):
    # The real webhook call (the notebook passes a fake one instead). Run song answers when it has finished,
    # so the timeout is long. The header secret is sent when N8N_WEBHOOK_SECRET is set in .env.
    import requests
    secret = os.getenv("N8N_WEBHOOK_SECRET", "").strip()
    headers = {"X-El-Oido-Secret": secret} if secret else {}
    return requests.post(url, json=payload, headers=headers, timeout=600)


def rerun_beats(song_id):
    # beats.py --force for this song; returns (ok, last lines of its output)
    proc = subprocess.run([sys.executable, str(ROOT / "src" / "beats.py"), "--id", str(song_id), "--force"],
                          capture_output=True, text=True, cwd=ROOT)
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip().splitlines()[-3:]


def song_list(results_dir=bt.RESULTS):
    # [(label, id)], unsure songs first, then the rest by id
    names = {int(r["id"]): r["title"] for _, r in load_songs().iterrows() if r["id"].strip().isdigit()}
    items = []
    for p in sorted(Path(results_dir).glob("*_beats.json")):
        b = json.loads(p.read_text(encoding="utf-8"))
        tag = "unsure" if b.get("unsure") else b["one_source"]
        items.append((not b.get("unsure"), b["id"], f"#{b['id']:02d} {names.get(b['id'], '')} ({tag}, confidence {b['confidence']})"))
    return [(label, song_id) for _, song_id, label in sorted(items)]


def load_beats(song_id, results_dir=bt.RESULTS):
    return json.loads(bt.result_path(song_id, results_dir).read_text(encoding="utf-8"))


def parse_taps(text):
    # "12.3, 14.9" -> [12.3, 14.9]
    return [float(x) for x in str(text or "").replace(";", ",").split(",") if x.strip()]


def check_taps(taps, beats):
    # (ok, message): at least 4 taps, snapped to the nearest beat, spacing 8 beats (4 = half speed, 16 = double)
    if len(taps) < MIN_TAPS:
        return False, f"{len(taps)} taps: tap at least {MIN_TAPS} times, once on every \"1\""
    idx = sorted(bt.nearest(beats, t) for t in taps)
    spacing = float(np.median(np.diff(idx)))
    if 7 <= spacing <= 9:
        return True, f"{len(taps)} taps on beats {idx}: every {spacing:g} beats, good"
    if 3.5 <= spacing <= 4.5:
        return True, f"{len(taps)} taps on beats {idx}: every {spacing:g} beats, the BPM is half speed and will be doubled"
    if 14 <= spacing <= 18:
        return True, f"{len(taps)} taps on beats {idx}: every {spacing:g} beats, the BPM is double speed and will be halved"
    return False, f"{len(taps)} taps on beats {idx}: every {spacing:g} beats is uneven, clear and tap again"


def save_taps(song_id, taps, post, fixes_csv=bt.FIXES_CSV, rerun=rerun_beats, url=None):
    # 1. save the taps first, 2. re-run beats.py, 3. call n8n; the tap stays saved whatever happens after 1
    url = N8N_WEBHOOK_URL if url is None else url
    at = datetime.now().isoformat(timespec="seconds")
    fixes_csv = Path(fixes_csv)
    new_file = not fixes_csv.exists()
    fixes_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(fixes_csv, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(FIXES_HEADER)
        w.writerows([[song_id, "tap", round(t, 3), at] for t in taps])
    lines = [f"Saved {len(taps)} taps for #{song_id:02d}."]
    ok, out = rerun(song_id)
    lines.append("Beats updated." if ok else f"beats.py failed: {' '.join(out)}")
    if not url:
        lines.append("N8N_WEBHOOK_URL is not set in .env: run events, sections and the map yourself.")
        return "\n\n".join(lines)
    try:
        r = post(url, {"id": song_id, "from_step": "events"})
        status = getattr(r, "status_code", 200)
        try:
            reply = r.json().get("status", "unknown")   # Run song's reply: done, skipped, failed or invalid
        except Exception:
            reply = "unknown"
        lines.append(f"n8n rebuilt events, sections and the map: {reply}." if status < 400 else
                     f"n8n answered with error {status}: the tap is saved, start the rebuild in n8n.")
    except Exception:
        lines.append("n8n is not reachable (is it running?): the tap is saved, start the rebuild when n8n runs.")
    return "\n\n".join(lines)


def player_html(song_id, bar):
    # Plain audio player that starts at the "1" of the chosen 8-count
    b = load_beats(song_id)
    i = min(b["one_beat"] + 8 * max(0, int(bar or 1) - 1), len(b["beats"]) - 1)
    src = ui.file_url(find_audio(song_id))
    return (f'<audio id="eo-tap-audio" controls preload="auto" style="width:100%" '
            f'src="{src}#t={b["beats"][i]:.2f}"></audio>')


def info_md(song_id):
    b = load_beats(song_id)
    return (f"BPM {b['bpm_median']} (measured) · \"1\" from {b['one_source']} · "
            f"confidence {b['confidence']} (estimate){' · unsure' if b.get('unsure') else ''}")


TAP_JS = """(taps, song) => {
  const a = document.querySelector('#eo-tap-audio');
  if (!a) return [taps, song];
  const t = a.currentTime.toFixed(3);
  return [taps ? taps + ', ' + t : t, song];
}"""
SPACE_JS = """() => {
  document.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    if (e.code === 'Space' && tag !== 'input' && tag !== 'textarea') {
      e.preventDefault();
      document.querySelector('#eo-tap-btn')?.click();
    }
  });
}"""


def build_demo(post=real_post):
    songs = song_list()
    first = songs[0][1] if songs else None
    with gr.Blocks(title="El Oído: tap the 1") as demo:
        ui.make_static(ui.header_html(ui.file_url(ROOT / "brand" / "logo.png"), 'Tap the "1"'))
        song = gr.Dropdown(choices=songs, value=first, label="Song (unsure songs first)")
        info = gr.Markdown(info_md(first) if first else "No beats files yet: run src/beats.py first.")
        bar = gr.Number(value=1, minimum=1, precision=0, label="Play from 8-count")
        player = gr.HTML(player_html(first, 1) if first else "")
        gr.Markdown("Press play, then press TAP (or the space bar) on every \"1\" for a few 8-counts.")
        tap = gr.Button("TAP", variant="primary", size="lg", elem_id="eo-tap-btn")
        taps = gr.Textbox(label="Taps (seconds)", value="")
        status = gr.Markdown()
        with gr.Row():
            clear = gr.Button("Clear taps")
            save = gr.Button("Save", variant="primary")

        def on_song(song_id):
            return info_md(song_id), player_html(song_id, 1), 1, "", ""

        def on_tap(text, song_id):
            return text, check_taps(parse_taps(text), load_beats(song_id)["beats"])[1]

        def on_save(song_id, text):
            t = parse_taps(text)
            ok, message = check_taps(t, load_beats(song_id)["beats"])
            if not ok:
                return message, text, info_md(song_id)
            return save_taps(song_id, t, post), "", info_md(song_id)

        song.change(on_song, [song], [info, player, bar, taps, status])
        bar.change(lambda s, n: player_html(s, n), [song, bar], [player])
        tap.click(on_tap, [taps, song], [taps, status], js=TAP_JS)
        clear.click(lambda: ("", ""), None, [taps, status])
        save.click(on_save, [song, taps], [status, taps, info])
        demo.load(None, js=SPACE_JS)
    return demo


def launch(demo, **extra):
    # El Oído theme, port 7862; the player may read audio/ and the logo from brand/
    return demo.launch(**theme.LAUNCH, server_port=PORT,
                       allowed_paths=[str(ROOT / "audio"), str(ROOT / "brand")], **extra)


if __name__ == "__main__":
    launch(build_demo())
