"""EO-11 practice app, 4 tabs: Song, Draw, Quiz (Which song, What comes next, Cards, weak songs) and Tap "1".
EO-12 "Add a song" (a closed fold at the bottom of Song): save a new song, run the pipeline in n8n, follow its steps.
EO-13 lyrics under the player (data/results/NN_lyrics.json, git-ignored), Song in two columns on a laptop (eo-main |
eo-side, stacked on a phone in the same order), Quiz and Tap "1" phone-wide (eo-narrow), new songs without cloud layers.
EO-14 "Edit choreo" (a closed fold under Choreo notes in Song): add, edit and drop a choreo idea in Airtable.

Run from the repo root:  caffeinate -i .venv/bin/python practice/app.py   (caffeinate keeps the Mac awake)
Laptop: http://localhost:7860 · phone on the home Wi-Fi: APP_BASE_URL · login with APP_PASSWORD (any user name).
APP_SHARE=true also opens a Gradio share link (D21); it changes at every start. Settings come from .env.
The look comes from practice/ui (README.md there); the questions and the practice log live in drills.py.
"""
import csv
import json
import math
import os
import random
import shutil
import socket
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import gradio as gr
import requests
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))              # so "ui" and "drills" import from practice/
import beats as bt
import choreo_edit as ce                   # EO-14 add, edit and drop a choreo idea in Airtable
import drills as dr
import layers as ly                        # EO-05 layer flags (data/layer_flags.csv)
import run_step as rs                      # EO-09 the 7 steps and data/run_log.csv
import songs                               # EO-03 add_song, the audio lookup, real_length
import split_cloud as sc                   # EO-04b MODELS: one MVSep run per model
import tap_one as tap                      # EO-05 tap page: its functions are reused here
from ui import components as ui, mixer, theme

load_dotenv(ROOT / ".env")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
APP_SHARE = os.getenv("APP_SHARE", "false").strip().lower() == "true"
APP_BASE_URL = os.getenv("APP_BASE_URL", "").strip()
LOGO = ui.file_url(ROOT / "brand" / "logo.png")
CHOICES = ["break", "mambo", "coro", "hit"]
NONE_YET = '<p class="eo eo-muted">none yet</p>'
MODES = ["Which song", "What comes next", "Cards"]   # the Quiz tab's mode picker
REBUILDS = {}                              # song id -> last answer from n8n after a shift
UPLOAD_EXT = [".mp3", ".m4a"]              # Add a song: file types it takes
MIN_S = 30                                 # Add a song: a song must be longer than this (seconds)
CLOUD_RUNS = len(sc.MODELS)                # MVSep runs split_cloud.py makes for a new song (read from the script)
RUNS = {}                                  # song id -> how the last Add a song run ended
NEW_IDEA = "new"                           # Edit choreo: the picker's value for "New idea"
FINISH = threading.Lock()                  # one finish per run (the reply thread or the timer, whichever comes first)


# ---------- Song view ----------

def mix_layers(req):
    # Called by the lanes (Solo and Mute) with {"song": id, "lanes": [...]}; returns the address of the audio to play
    song = dr.load_map(req["song"])
    path = mixer.make_mix(ROOT, song, req["lanes"])
    return ui.file_url(path) if path else dr.audio_url(song["id"])


def event_list(m, events):
    # A moments list (play buttons start one 8-count early, lead_in) or "none yet"
    return ui.moments_html(dict(m, events=events)) if events else NONE_YET


def map_text(song_id):
    # The text count map (NN_map.md) for the closed "Count map (text)" fold
    return f"```\n{(dr.RESULTS / f'{song_id:02d}_map.md').read_text(encoding='utf-8')}\n```"


def load_lyrics(song_id):
    # EO-13 data/results/NN_lyrics.json, or None when the song has no lyrics yet (the card then says so)
    path = dr.RESULTS / f"{song_id:02d}_lyrics.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def song_view(song_id, t=0.0):
    # Everything Song view shows for one song, opened at t seconds
    m = dr.load_map(song_id)
    t = min(max(float(t), 0.0), m["duration"])
    p = dr.load_patterns()
    chip = ui.chip("check layers", "soft") if dr.check_layers(m) else ""
    return [song_id, song_id, ui.header_html(LOGO, "El Oído", chip) + ui.song_title_html(m), ui.lanes_html(m, t, mixable=True),
            ui.player_html(m, dr.audio_url(song_id), t), ui.lyrics_html(load_lyrics(song_id), t), ui.overview_html(m, t),
            ui.count_html(m, t),
            ui.moments_html(dict(m, events=dr.moment_events(m))), event_list(m, dr.standout_events(song_id, p)),
            event_list(m, dr.choreo_events(m, p)), f"Similar songs: {dr.similar_text(song_id, p)}",
            REBUILDS.get(song_id, ""), map_text(song_id)]


def link_target(params, ids):
    # Airtable play link ?song=N&t=seconds -> (N, t); no link or an unknown song opens the first song at 0
    try:
        song, t = int(params.get("song", "")), float(params.get("t", 0) or 0)
    except ValueError:
        return ids[0], 0.0
    return (song, t) if song in ids else (ids[0], 0.0)


def on_load(request: gr.Request):
    # Runs when the page opens (after the login page too: the browser keeps ?song=N&t=seconds in its address)
    return song_view(*link_target(dict(request.query_params), dr.map_ids()))


def n8n_up(url):
    # True when n8n's host and port answer (a 2 s try; no request is sent)
    u = urlparse(url)
    try:
        socket.create_connection((u.hostname, u.port or 80), timeout=2).close()
        return True
    except OSError:
        return False


def rebuild(song_id, post, url):
    # Background thread: n8n answers only when events, sections and the map are rebuilt
    try:
        r = post(url, {"id": song_id, "from_step": "events"})
        status = getattr(r, "status_code", 200)
        try:
            reply = r.json().get("status", "unknown")
        except Exception:
            reply = "unknown"
        REBUILDS[song_id] = f"Last rebuild in n8n: {reply}." if status < 400 else f"n8n answered with error {status}."
    except Exception:
        REBUILDS[song_id] = "n8n did not answer: the fix is saved, start the rebuild in n8n."
    print(f"song {song_id}: {REBUILDS[song_id]}")


def save_shift(song_id, delta, post=tap.real_post, fixes_csv=None, rerun=tap.rerun_beats, url=None, up=n8n_up):
    # 1. save the shift in one_fixes.csv, 2. re-run beats.py, 3. n8n rebuilds from events on, in the background.
    # The shift stays saved whatever happens after 1.
    url = tap.N8N_WEBHOOK_URL if url is None else url
    fixes_csv = Path(fixes_csv or bt.FIXES_CSV)
    new = not fixes_csv.exists()
    with open(fixes_csv, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(tap.FIXES_HEADER)
        w.writerow([song_id, "shift", f"{delta:+d}", datetime.now().isoformat(timespec="seconds")])
    lines = [f'Saved: the "1" of #{song_id:02d} moves {delta:+d} beat.']
    ok, out = rerun(song_id)
    lines.append("Beats updated." if ok else f"beats.py failed: {' '.join(out)}")
    if not url:
        lines.append("N8N_WEBHOOK_URL is not set in .env: run events, sections and the map yourself.")
    elif not up(url):
        lines.append("n8n is not reachable (is it running?): start the rebuild from events when n8n runs.")
    else:
        threading.Thread(target=rebuild, args=(song_id, post, url), daemon=True).start()
        lines.append("Rebuilding in n8n, reopen the song in a minute.")
    return "\n\n".join(lines)


def on_shift(song_id, evt: gr.EventData):
    # The count card's -1 and +1 buttons
    data = getattr(evt, "_data", None) or {}
    if data.get("action") != "shift":
        return gr.update()
    return save_shift(song_id, int(data["delta"]))


def save_tap_rows(song_id, taps, post=tap.real_post, fixes_csv=None, rerun=tap.rerun_beats, url=None, up=n8n_up):
    # Tap tab: tap_one.save_taps saves the taps and re-runs beats.py; n8n then rebuilds in the background (as the shift)
    url = tap.N8N_WEBHOOK_URL if url is None else url
    saved = tap.save_taps(song_id, taps, post, fixes_csv=fixes_csv or bt.FIXES_CSV, rerun=rerun, url="")
    if not url:
        return saved                                  # its last line already says the webhook URL is not set
    lines = saved.split("\n\n")[:-1]                  # drop that "not set" line: n8n is called below
    if not up(url):
        lines.append("n8n is not reachable (is it running?): the taps are saved, start the rebuild from events when n8n runs.")
    else:
        threading.Thread(target=rebuild, args=(song_id, post, url), daemon=True).start()
        lines.append("Rebuilding in n8n, reopen the song in a minute.")
    return "\n\n".join(lines)


# ---------- Quiz tab ----------

def scored(score, right):
    return {"asked": score["asked"] + 1, "right": score["right"] + right, "streak": score["streak"] + 1 if right else 0}


def score_row(score):
    return ui.score_html(score["streak"], score["right"], score["asked"], dr.weakest(3))


def name_view(q):
    # Which song: the clip, the 4 titles (an update of the one radio, never a new radio), no result yet
    return dr.clip_html(dr.audio_url(q["song"]), q["start"], q["end"]), gr.update(choices=q["choices"], value=None), ""


def on_name(pick, q, score):
    if q["answered"] or not pick:
        return gr.update(), q, score, gr.update()
    right = pick == q["answer"]
    dr.log_answer("name", q["song"], "name that song", pick, right)
    score = scored(score, right)
    text = "Right!" if right else f"No: it was {q['answer']}."
    return f"{text} (#{q['song']:02d}, from {ui.clock(q['start'])})", dict(q, answered=True), score, score_row(score)


def moment_of(q):
    return {"time": q["time"], "type": q["type"]}


def next_view(q, score):
    # What comes next: header, question, who plays up to the stop, the player and the 4 answers
    m = dr.load_map(q["song"])
    return (ui.practice_header_html(LOGO, score["asked"] % 10, 10), ui.question_html(m, moment_of(q)),
            ui.stop_html(m, moment_of(q), dr.HIDDEN), ui.practice_player_html(m, moment_of(q), dr.audio_url(q["song"])),
            ui.answers_html(CHOICES))


def on_next_answer(q, score, evt: gr.EventData):
    # An answer button: mark right and wrong, log it, and turn the player into "Hear the moment"
    pick = (getattr(evt, "_data", None) or {}).get("choice")
    if q["answered"] or pick not in CHOICES:
        return gr.update(), gr.update(), q, score, gr.update()
    right = pick == q["type"]
    dr.log_answer("next", q["song"], f"what comes next at {q['time']}", pick, right)
    score = scored(score, right)
    m = dr.load_map(q["song"])
    return (ui.answers_html(CHOICES, pick, q["type"]),
            ui.practice_player_html(m, moment_of(q), dr.audio_url(q["song"]), revealed=True),
            dict(q, answered=True), score, score_row(score))


def flash_view(c):
    # The question only; the answer and its play button come with "Show answer"
    return f"### {c['q']}", "", ""


def on_show(c):
    return f"**{c['a']}**", dr.clip_html(dr.audio_url(c["song"]), c["t"])


def new_name():
    q = dr.name_question()
    return (q, *name_view(q))


def new_next(score):
    q = dr.next_question()
    return (q, *next_view(q, score))


def on_grade(right, c, score):
    # "I knew it" or "I missed it": log it, then the next card
    dr.log_answer("flash", c["song"], c["q"], "knew" if right else "missed", right)
    score = scored(score, right)
    c = dr.flash_question()
    return (c, score, score_row(score), *flash_view(c))


def on_mode(mode):
    # The mode picker shows one of the three quiz groups
    return [gr.update(visible=mode == k) for k in MODES]


# ---------- Draw ----------

RANDOM = "Random (blind)"


def draw_choices():
    # The Draw picker: Random first, then every song with audio
    names = dr.song_names()
    return [RANDOM] + [(f"#{i:02d} {names.get(i, '')}", i) for i in sorted(dr.audio_files())]


def on_draw(pick=RANDOM):
    # The picked song, or a random song with audio, from the start, in a plain player; nothing of the map shows
    # (no title, song map, text or lyrics: the lyrics card is emptied)
    song = random.choice(sorted(dr.audio_files())) if pick in (None, RANDOM) else int(pick)
    return (song, dr.clip_html(dr.audio_url(song), 0), "Song drawn. Listen, count, then reveal the map.", "", "", "",
            gr.update(visible=False), ui.lyrics_html(None))


def on_reveal(song):
    # (note, player, title, song map, text map, fold, lyrics). After Reveal the El Oído player replaces the plain one,
    # so a tap on the song map plays from that 8-count (press play again); the lyrics card fills only here
    if song is None:
        return "Draw a song first.", gr.update(), "", "", "", gr.update(visible=False), ui.lyrics_html(None)
    if song not in dr.map_ids():
        return (f"#{song:02d} {dr.song_names().get(song, '')}: no map yet (run the pipeline for this song).", gr.update(),
                "", "", "", gr.update(visible=False), ui.lyrics_html(None))
    m = dr.load_map(song)
    return ("Map revealed: press play again, or tap the song map to play from that 8-count.",
            ui.player_html(m, dr.audio_url(song), 0.0), ui.song_title_html(m), ui.overview_html(m, 0.0), map_text(song),
            gr.update(visible=True), ui.lyrics_html(load_lyrics(song), 0.0))


# ---------- Add a song (EO-12) ----------

def song_choices():
    # The Song tab's picker: songs with a map
    names = dr.song_names()
    return [(f"#{i:02d} {names.get(i, '')}", i) for i in dr.map_ids()]


def has_audio(file_name, audio_dir=ROOT / "audio"):
    # True when the audio/ root holds <file_name>.<ext>: the pipeline's rule (split_local.find_audio, no subfolders)
    return any(p.is_file() and p.suffix.lower() in songs.AUDIO_EXT and songs.nfc(p.stem) == file_name
               for p in Path(audio_dir).glob("*"))


def missing_choices(songs_csv=songs.SONGS_CSV, audio_dir=ROOT / "audio"):
    # Listed songs without an audio file, for "or choose a listed song without audio"
    rows = songs.load_songs(songs_csv)
    return [(f"#{int(r['id']):02d} {r['title']} ({r['artist']})", int(r["id"])) for _, r in rows.iterrows()
            if r["id"].strip().isdigit() and not has_audio(r["file_name"], audio_dir)]


def credits(seconds):
    # MVSep estimate, split_cloud.py's formula: full minutes (at least 1) x one run per model
    return max(1, math.floor(seconds / 60)) * CLOUD_RUNS


def set_status(song_id, status, songs_csv=songs.SONGS_CSV):
    # songs.csv status column: added, running, done or failed; every other cell stays as it is
    with open(songs_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    col = rows[0].index("status")
    for r in rows[1:]:
        if r[0].strip() == str(song_id):
            r[col] = status
    with open(songs_csv, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def save_song(title, artist, version, file, listed=None, songs_csv=songs.SONGS_CSV, audio_dir=ROOT / "audio"):
    # Check the file and the list, then save. Returns (message, song id or None when nothing was saved).
    # A listed song without audio gets the file under its own id and file name; a song with audio is a duplicate.
    if not file:
        return "Choose an audio file (.mp3 or .m4a).", None
    ext = Path(file).suffix.lower()
    if ext not in UPLOAD_EXT:
        return f"Wrong file type ({ext or 'no extension'}): use an .mp3 or .m4a file. Nothing saved.", None
    seconds = songs.real_length(file)
    if seconds is None:
        return "Could not read the length of this file: is it an audio file? Nothing saved.", None
    if seconds <= MIN_S:
        return f"The file is {seconds} s long (measured): a song must be longer than {MIN_S} s. Nothing saved.", None
    rows = songs.load_songs(songs_csv)
    if listed:
        same = rows[rows["id"] == str(int(listed))]
    elif not (title or "").strip() or not (artist or "").strip():
        return "Give a title and an artist, or choose a listed song without audio.", None
    else:
        key = lambda text: " ".join(songs.nfc(text).casefold().split())   # same words, any case and spacing
        same = rows[(rows["title"].map(key) == key(title)) & (rows["artist"].map(key) == key(artist))]
    if len(same):
        row = same.iloc[0]
        song_id, file_name = int(row["id"]), row["file_name"]
        if has_audio(file_name, audio_dir):
            return (f"Already in the list with audio: #{song_id:02d} {row['title']} ({row['artist']}). "
                    "Nothing saved."), None
        what = f"Attached to the listed song #{song_id:02d} {row['title']} (same id and file name)"
    else:
        song_id = songs.add_song(title.strip(), artist.strip(), (version or "").strip(), csv_path=songs_csv)
        file_name = songs.safe_file_name(song_id, artist.strip(), title.strip())
        what = f"Added as #{song_id:02d}"
    shutil.copy2(file, Path(audio_dir) / f"{file_name}{ext}")
    minutes = max(1, math.floor(seconds / 60))
    return (f"{what}: audio/{file_name}{ext}, {seconds:.0f} s (measured).\n\n"
            f"Cloud layers: about {credits(seconds)} MVSep credits (estimate: {minutes} min x {CLOUD_RUNS} runs). "
            'Untick "Include cloud layers" to skip them, then press Run.'), song_id


def run_patterns():
    # EO-10 patterns.py across every map (it also updates Airtable when AIRTABLE_TOKEN is set); returns (ok, last lines)
    p = subprocess.run([sys.executable, str(ROOT / "src" / "patterns.py")], capture_output=True, text=True, cwd=ROOT)
    return p.returncode == 0, (p.stdout + p.stderr).strip().splitlines()[-3:]


def finish(song_id, ok, message, runner=run_patterns, songs_csv=songs.SONGS_CSV):
    # The end of a run, once: songs.csv status, patterns.py when it went well, the answer for the status panel
    with FINISH:
        if song_id in RUNS:
            return
        set_status(song_id, "done" if ok else "failed", songs_csv)
        if ok:
            p_ok, out = runner()
            message += " Patterns updated." if p_ok else f" patterns.py failed: {' '.join(out)}"
        RUNS[song_id] = {"status": "done" if ok else "failed", "message": message}


def run_song(payload, post, url, runner, songs_csv):
    # Background thread: Run song answers when every step has finished (or one failed)
    song_id = payload["id"]
    try:
        r = post(url, payload)
        try:
            reply = r.json().get("status", "unknown")   # done, skipped, failed or invalid
        except Exception:
            reply = "unknown"
        if getattr(r, "status_code", 200) >= 400:
            reply = f"error {r.status_code}"
    except requests.exceptions.ReadTimeout:
        return            # a long run outlasts the 10 min wait: n8n goes on, the timer finishes from run_log.csv
    except Exception:
        set_status(song_id, "added", songs_csv)
        RUNS[song_id] = {"status": "added", "message": "n8n did not answer: the song is saved (status added). "
                                                       "Press Retry when n8n runs."}
        return
    finish(song_id, reply in ("done", "skipped"), f"n8n replied: {reply}.", runner, songs_csv)


def start_run(song_id, cloud, post=tap.real_post, url=None, up=n8n_up, runner=run_patterns, songs_csv=songs.SONGS_CSV):
    # Send Run song's request in a background thread. Returns (message, request); request is None when nothing was sent.
    url = tap.N8N_WEBHOOK_URL if url is None else url
    if not song_id:
        return "Save a song first.", None
    if not url:
        return "N8N_WEBHOOK_URL is not set in .env: the song is saved (status added), run it in n8n.", None
    if not up(url):
        return "n8n is not reachable (is it running?): the song is saved (status added), press Run when n8n runs.", None
    payload = {"id": int(song_id), "force": False, "from_step": None, "skip_cloud": not cloud}
    req = {"id": int(song_id), "since": datetime.now().isoformat(timespec="seconds"), "payload": payload}
    RUNS.pop(int(song_id), None)
    set_status(song_id, "running", songs_csv)
    threading.Thread(target=run_song, args=(payload, post, url, runner, songs_csv), daemon=True).start()
    return "Running in n8n (a new song can take many minutes): the steps below update every few seconds.", req


def log_steps(req, log=rs.LOG):
    # {step: last status} from run_log.csv rows of this song written since the request
    last = {}
    if Path(log).exists():
        with open(log, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["song"] == str(req["id"]) and r["when"] >= req["since"]:
                    last[r["step"]] = r["status"]
    return last


def status_view(req, log=rs.LOG):
    # (text, a step failed): the 7 steps from run_log.csv rows of this song written since the request
    if not req:
        return "No run yet.", False
    last = log_steps(req, log)
    lines = [f"- {step}: {last.get(step, 'waiting')}" for step in rs.STEPS]
    failed = [step for step in rs.STEPS if last.get(step) == "failed"]
    if failed:
        lines.append(f"\n**Step {failed[0]} failed.** Fix the cause, then press Retry.")
    return f"**#{req['id']:02d} pipeline**\n\n" + "\n".join(lines), bool(failed)


def after_done(song_id, results_dir=bt.RESULTS, flags_csv=ly.FLAGS_CSV):
    # (lines, unsure) after a finished run: is the guess for the "1" unsure, and which layers are flagged
    lines, unsure = [], False
    beats = bt.result_path(song_id, results_dir)
    if beats.exists():
        conf = tap.load_beats(song_id, results_dir)["confidence"]
        unsure = conf < bt.UNSURE_BELOW
        if unsure:
            lines.append(f'The guess for the "1" is unsure (confidence {conf}, estimate): tap it in the Tap "1" tab.')
    if Path(flags_csv).exists():
        with open(flags_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["song"] == str(song_id):
                    lines.append(f"Check layer {r['layer']} ({r['reason']}): rate it in data/layer_review.csv "
                                 "(EO-05 layer review), then re-run from layers.")
    return lines, unsure


def on_tick(req, log=rs.LOG, runner=run_patterns, songs_csv=songs.SONGS_CSV):
    # Timer: the status panel. Once the run has ended, polling stops; after "done" the song pickers refresh,
    # Tap "1" opens on the song when its "1" is unsure, and flagged layers are named.
    keep = gr.update()
    text, failed = status_view(req, log)
    if req and req["id"] not in RUNS:
        # No reply yet (it may have timed out): run_log.csv decides. The last step (lyrics) done or skipped = done; a failed step = failed
        if failed or log_steps(req, log).get(list(rs.STEPS)[-1]) in ("done", "skip"):
            finish(req["id"], not failed, "From data/run_log.csv (no reply from n8n yet).", runner, songs_csv)
    run = RUNS.get(req["id"]) if req else None
    if not run:
        return text, gr.update(visible=failed), keep, keep, keep, keep, keep
    lines, unsure = after_done(req["id"]) if run["status"] == "done" else ([], False)
    tap_pick = gr.update(choices=tap.song_list(), value=req["id"]) if unsure else gr.update(choices=tap.song_list())
    return ("\n\n".join([text, run["message"]] + lines), gr.update(visible=failed or run["status"] != "done"),
            gr.Timer(active=False), gr.update(choices=song_choices()), tap_pick, gr.update(choices=missing_choices()),
            gr.Tabs(selected="tap") if unsure else keep)


# ---------- Edit choreo (EO-14) ----------

def idea_choices(song_id):
    # The Edit choreo picker: "New idea", then this song's ideas (not dropped) from patterns.json
    return [("New idea", NEW_IDEA)] + [(f"bar {r['bar']} count {r['count']} · {r['idea']}", r["rec"])
                                       for r in ce.song_ideas(song_id, dr.load_patterns())]


def edit_reset(song_id):
    # (picker, idea, move idea, bar, count, status, note): an empty form for this song
    return gr.update(choices=idea_choices(song_id), value=NEW_IDEA), "", "", None, "", "idea", ""


def on_idea(song_id, pick):
    # Picking an idea fills the form; "New idea" empties it
    r = next((r for r in ce.song_ideas(song_id, dr.load_patterns()) if r["rec"] == pick), None)
    if r is None:
        return "", "", None, "", "idea", ""
    return r["idea"], r["move_idea"], r["bar"], str(r["count"]), r["status"] if r["status"] in ce.STATUSES else "idea", ""


def on_spot(song_id, evt: gr.EventData):
    # "Use current spot": bar and count of the player's time now (both stay editable)
    data = getattr(evt, "_data", None) or {}
    if data.get("action") != "spot":
        return gr.update(), gr.update(), gr.update()
    bar, count = ui.bar_count(dr.load_map(song_id), float(data.get("t") or 0))
    if bar < 1:
        return gr.update(), gr.update(), 'Move after the first "1", then tap Use current spot again.'
    return bar, str(count), ""


def after_write(song_id, rec, message):
    # (note, Choreo notes list, picker) after a save or drop; the song map and moments stay as they are
    m = dr.load_map(song_id)
    return (message, event_list(m, dr.choreo_events(m, dr.load_patterns())),
            gr.update(choices=idea_choices(song_id), value=rec or NEW_IDEA))


def on_save_idea(song_id, pick, idea, move, bar, count, status):
    # Save: a new record for "New idea", else an update of the picked one
    row = {"idea": idea, "move_idea": move, "bar": bar, "count": count, "status": status}
    rec, message = ce.save(ce.connect(), row, dr.load_map(song_id), None if pick == NEW_IDEA else pick,
                           APP_BASE_URL, dr.RESULTS / "patterns.json")
    return after_write(song_id, rec, message) if rec else (message, gr.update(), gr.update())


def on_drop_idea(song_id, pick):
    # Drop: Status "dropped" in Airtable, then the idea is hidden here and the form is empty again
    rec, message = ce.drop(ce.connect(), None if pick == NEW_IDEA else pick, dr.RESULTS / "patterns.json")
    if not rec:
        return (message, *[gr.update()] * 7)
    return (*after_write(song_id, None, message), "", "", None, "", "idea")


# ---------- The page ----------

def build_demo():
    ids = dr.map_ids()
    first = dr.load_map(ids[0])
    zero = {"asked": 0, "right": 0, "streak": 0}
    nq, fq, cq = dr.name_question(), dr.next_question(), dr.flash_question()
    with gr.Blocks(title="El Oído") as demo:
        with gr.Tabs() as tabs:
            # Song is the first tab, so a play link (?song=N&t=seconds) lands here: a player in a hidden tab ignores eo-seek
            with gr.Tab("Song"):
                current = gr.State(ids[0])
                head = ui.make_static(ui.header_html(LOGO, "El Oído") + ui.song_title_html(first))
                picker = gr.Dropdown(choices=song_choices(), value=ids[0],
                                     label="Song", container=False)
                # EO-13: two columns on a laptop (eo-main | eo-side); on a phone they stack in this same order
                with gr.Row(equal_height=False):
                    with gr.Column(scale=3, min_width=420, elem_classes="eo-main"):
                        lanes = ui.make_lanes(first, 0.0, mix_layers=mix_layers)
                        player = ui.make_player(first, dr.audio_url(ids[0]), 0.0)
                        lyrics = ui.make_lyrics(load_lyrics(ids[0]), 0.0)   # EO-13: right under the player
                        overview = ui.make_overview(first, 0.0)
                        count = ui.make_count(first, 0.0)
                        shift_note = gr.Markdown()
                    with gr.Column(scale=2, min_width=420, elem_classes="eo-side"):
                        moments = ui.make_moments(dict(first, events=dr.moment_events(first)))
                        gr.Markdown("**Standouts** (patterns.json; rare = guess)")
                        standouts = ui.make_moments(dict(first, events=[]))     # filled when the page opens (on_load)
                        gr.Markdown("**Choreo notes**")
                        choreo = ui.make_moments(dict(first, events=[]))
                        # EO-14: add, edit and drop a choreo idea in Airtable (Status dropped = hidden in the app)
                        with gr.Accordion("Edit choreo", open=False):
                            cpick = gr.Dropdown(choices=idea_choices(ids[0]), value=NEW_IDEA, label="Idea to edit")
                            cidea = gr.Textbox(label="Idea")
                            cmove = gr.Textbox(label="Move idea", lines=2)
                            cspot = ui.make_spot()
                            with gr.Row():
                                cbar = gr.Number(label="Bar")
                                ccount = gr.Textbox(label="Count (1 to 8, & allowed)")
                            cstatus = gr.Radio(ce.STATUSES, value="idea", label="Status")
                            with gr.Row():
                                csave = gr.Button("Save", variant="primary")
                                cdrop = gr.Button("Drop")
                            cnote = gr.Markdown()
                        similar = gr.Markdown()
                        with gr.Accordion("Count map (text)", open=False):
                            the_text = gr.Markdown(map_text(ids[0]))
                        # EO-12 Add: a closed fold here, because a 5th tab does not fit a 390 px phone screen
                        with gr.Accordion("Add a song", open=False):
                            gr.Markdown("The file goes to audio/ and the full pipeline runs on the laptop (n8n).")
                            atitle = gr.Textbox(label="Title")
                            alisted = gr.Dropdown(choices=missing_choices(), value=None,
                                                  label="or choose a listed song without audio")
                            aartist = gr.Textbox(label="Artist")
                            aversion = gr.Textbox(label="Version (optional)")
                            afile = gr.File(label="Audio file (.mp3 or .m4a)", file_types=UPLOAD_EXT, type="filepath")
                            asave = gr.Button("Save", variant="primary")
                            anote = gr.Markdown()
                            saved = gr.State(None)                   # id of the saved song
                            # EO-13: unticked, so a new song runs without cloud layers (skip_cloud true, no MVSep credits)
                            acloud = gr.Checkbox(value=False, label="Include cloud layers")
                            arun = gr.Button("Run", variant="primary")
                            areq = gr.State(None)                    # the last request sent (id, since, payload)
                            astatus = gr.Markdown()
                            aretry = gr.Button("Retry", visible=False)
                            timer = gr.Timer(3, active=False)        # polls data/run_log.csv while a run is on
                view = [current, picker, head, lanes, player, lyrics, overview, count, moments, standouts, choreo, similar,
                        shift_note, the_text]
                form = [cpick, cidea, cmove, cbar, ccount, cstatus, cnote]   # EO-14: emptied for each song opened
                picker.input(song_view, picker, view).then(edit_reset, current, form)
                count.click(on_shift, current, shift_note)
                demo.load(on_load, None, view).then(edit_reset, current, form)
                cpick.input(on_idea, [current, cpick], form[1:])
                cspot.click(on_spot, current, [cbar, ccount, cnote])
                csave.click(on_save_idea, [current, cpick, cidea, cmove, cbar, ccount, cstatus], [cnote, choreo, cpick])
                cdrop.click(on_drop_idea, [current, cpick], [cnote, choreo, cpick, cidea, cmove, cbar, ccount, cstatus])

            with gr.Tab("Draw"):
                drawn = gr.State(None)
                dpick = gr.Dropdown(choices=draw_choices(), value=RANDOM, label="Song (Random keeps it blind)")
                draw = gr.Button("Draw a song", variant="primary")
                dplayer = ui.make_player(first, "", 0.0)
                dplayer.value = ""                           # empty until a draw: nothing of any map on the page
                dlyrics = ui.make_lyrics(None)               # EO-13: empty until Reveal, so it never gives the song away
                note = gr.Markdown()
                reveal = gr.Button("Reveal the map")
                dtitle = ui.make_static("")
                dmap = ui.make_overview(first, 0.0)
                dmap.value = ""                              # the song map shows only after Reveal
                with gr.Accordion("Count map (text)", open=False, visible=False) as dfold:
                    dtext = gr.Markdown()
                draw.click(on_draw, dpick, [drawn, dplayer, note, dtitle, dmap, dtext, dfold, dlyrics])
                reveal.click(on_reveal, drawn, [note, dplayer, dtitle, dmap, dtext, dfold, dlyrics])

            with gr.Tab("Quiz", elem_classes="eo-narrow") as quiz_tab:   # EO-13: phone-wide on a laptop too
                score = gr.State(zero)                       # one score for the three modes
                mode = gr.Radio(MODES, value=MODES[0], label="Quiz mode")
                with gr.Column(visible=True) as which:
                    nstate = gr.State(nq)
                    nclip = gr.HTML(name_view(nq)[0])
                    npick = gr.Radio(choices=nq["choices"], label="Which song is it?")
                    nresult = gr.Markdown()
                    nnext = gr.Button("Next song", variant="primary")
                with gr.Column(visible=False) as comes_next:
                    xstate = gr.State(fq)
                    fm = dr.load_map(fq["song"])
                    xhead = ui.make_static(ui.practice_header_html(LOGO, 0, 10))
                    xq = ui.make_static(ui.question_html(fm, moment_of(fq)))
                    xstop = ui.make_stop(fm, moment_of(fq))
                    xplayer = ui.make_practice_player(fm, moment_of(fq), dr.audio_url(fq["song"]))
                    answers = ui.make_answers(CHOICES)
                    xnext = gr.Button("Next moment", variant="primary")
                with gr.Column(visible=False) as cards:
                    cstate = gr.State(cq)
                    cquestion = gr.Markdown(flash_view(cq)[0])
                    show = gr.Button("Show answer")
                    canswer, cclip = gr.Markdown(), gr.HTML()
                    with gr.Row():
                        knew, missed = gr.Button("I knew it", variant="primary"), gr.Button("I missed it")
                score_box = ui.make_static(score_row(zero))
                gr.Markdown("**The 10 weakest songs** (share of missed answers in practice_log.csv)")
                weak = gr.Markdown(dr.weak_md())
                mode.change(on_mode, mode, [which, comes_next, cards])
                npick.input(on_name, [npick, nstate, score], [nresult, nstate, score, score_box]).then(dr.weak_md, None, weak)
                nnext.click(new_name, None, [nstate, nclip, npick, nresult])
                answers.click(on_next_answer, [xstate, score], [answers, xplayer, xstate, score, score_box]).then(
                    dr.weak_md, None, weak)
                xnext.click(new_next, score, [xstate, xhead, xq, xstop, xplayer, answers])
                show.click(on_show, cstate, [canswer, cclip])
                for btn, right in [(knew, True), (missed, False)]:
                    btn.click(lambda c, s, r=right: on_grade(r, c, s), [cstate, score],
                              [cstate, score, score_box, cquestion, canswer, cclip]).then(dr.weak_md, None, weak)
                quiz_tab.select(dr.weak_md, None, weak)

            with gr.Tab('Tap "1"', id="tap", elem_classes="eo-narrow"):
                tsongs = tap.song_list()
                tsong = gr.Dropdown(choices=tsongs, value=tsongs[0][1], label="Song (unsure songs first)")
                tinfo = gr.Markdown(tap.info_md(tsongs[0][1]))
                tbar = gr.Number(value=1, minimum=1, precision=0, label="Play from 8-count")
                tplayer = gr.HTML(tap.player_html(tsongs[0][1], 1))
                gr.Markdown('Press play, then press TAP on every "1" for a few 8-counts.')
                tap_btn = gr.Button("TAP", variant="primary", size="lg", elem_id="eo-tap-btn")
                taps = gr.Textbox(label="Taps (seconds)", value="")
                tstatus = gr.Markdown()
                with gr.Row():
                    clear, save = gr.Button("Clear taps"), gr.Button("Save", variant="primary")

                def on_tap_save(song_id, text):
                    t = tap.parse_taps(text)
                    ok, message = tap.check_taps(t, tap.load_beats(song_id)["beats"])
                    return (save_tap_rows(song_id, t), "") if ok else (message, text)

                tsong.change(lambda s: (tap.info_md(s), tap.player_html(s, 1), 1, "", ""), tsong,
                             [tinfo, tplayer, tbar, taps, tstatus])
                tbar.change(lambda s, n: tap.player_html(s, n), [tsong, tbar], tplayer)
                tap_btn.click(lambda text, s: (text, tap.check_taps(tap.parse_taps(text), tap.load_beats(s)["beats"])[1]),
                              [taps, tsong], [taps, tstatus], js=tap.TAP_JS)
                clear.click(lambda: ("", ""), None, [taps, tstatus])
                save.click(on_tap_save, [tsong, taps], [tstatus, taps])

        # EO-12 Add: wired here, after the Tap "1" tab, so a finished run can refresh its picker too
        def on_add(title, artist, version, file, listed):
            message, song_id = save_song(title, artist, version, file, listed)
            return message, song_id, gr.update(choices=missing_choices(), value=None)

        def on_run(song_id, cloud):
            message, req = start_run(song_id, cloud)
            return message, req, gr.Timer(active=req is not None), gr.update(visible=False)

        asave.click(on_add, [atitle, aartist, aversion, afile, alisted], [anote, saved, alisted])
        arun.click(on_run, [saved, acloud], [astatus, areq, timer, aretry])
        aretry.click(lambda req: on_run(req["id"], not req["payload"]["skip_cloud"]), areq, [astatus, areq, timer, aretry])
        timer.tick(on_tick, areq, [astatus, aretry, timer, picker, tsong, alisted, tabs])
    return demo


# ---------- Start ----------

def launch_settings(password, share, base_url=APP_BASE_URL):
    # (launch kwargs, message). The port comes from APP_BASE_URL (7860 when it has none).
    # A share link only with a password: anyone with the link could open the app.
    kwargs = dict(**theme.LAUNCH, server_name="0.0.0.0", server_port=urlparse(base_url).port or 7860,
                  allowed_paths=["audio", "brand", "stems"], favicon_path="brand/favicon.png",
                  auth=lambda u, p: p == password, share=bool(share and password))
    if not password:
        message = "APP_PASSWORD is empty in .env: the app does not start (anyone on the Wi-Fi could open it)."
        if share:
            message += " APP_SHARE=true: no share link without a password either."
    elif share:
        message = "APP_SHARE=true: a Gradio share link opens too; it changes at every start, copy it to your phone."
    else:
        message = "APP_SHARE=false: home Wi-Fi only, no share link."
    return kwargs, message


def main():
    kwargs, message = launch_settings(APP_PASSWORD, APP_SHARE)
    print(message)
    if not APP_PASSWORD:
        sys.exit(1)
    if not dr.quiz_ids():
        print("No song has both a map and an audio file yet: run the pipeline (EO-04 to EO-08) first.")
        sys.exit(1)
    os.chdir(ROOT)                       # allowed_paths and the favicon are relative to the repo root
    demo = build_demo()
    _, _, share_url = demo.launch(**kwargs, prevent_thread_lock=True)
    print(f"Laptop: http://localhost:{kwargs['server_port']} · phone on the home Wi-Fi: {APP_BASE_URL or '(set APP_BASE_URL)'}")
    if share_url:
        print(f"Share link (new at every start, copy it to your phone): {share_url}")
    demo.block_thread()


if __name__ == "__main__":
    main()
