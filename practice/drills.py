"""EO-11 practice data: song maps, patterns, the practice log and the questions (plain functions, no Gradio).

Numbers come from the song maps (EO-08) and patterns.json (EO-10): times, beats and BPM are measured; section labels
and event types are guesses unless Ayhan fixed them. Every answer goes into data/practice_log.csv.
"""
import csv
import json
import random
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # repo root (practice/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "practice"))
import patterns as pt                       # EO-10: shape, tempo group, Choreo times
from song_map import UI_TYPE, moment_rows   # EO-08: the up-to-15 moments sent to Airtable
from songs import AUDIO_EXT, load_songs, nfc
from ui import components as ui

RESULTS = ROOT / "data" / "results"
LOG_CSV = ROOT / "data" / "practice_log.csv"
FLAGS_CSV = ROOT / "data" / "layer_flags.csv"
LOG_HEADER = ["when", "tab", "song", "question", "answer", "right"]
TYPES = ["break", "mambo", "coro", "hit"]   # What comes next (Quiz): the answer buttons
CLIP_S = 10      # Which song (Quiz): clip length in seconds
HIDDEN = 2       # What comes next: stop this many beats before the moment


# ---------- Songs, maps and patterns ----------

def song_names():
    # {id: title} from data/songs.csv
    return {int(r["id"]): r["title"] for _, r in load_songs().iterrows() if r["id"].strip().isdigit()}


def audio_files():
    # {id: audio file} for songs whose file is in audio/ (same name rule as split_local.find_audio, without its exit)
    files = {nfc(p.stem): p for p in sorted((ROOT / "audio").glob("*")) if p.is_file() and p.suffix.lower() in AUDIO_EXT}
    return {int(r["id"]): files[r["file_name"]] for _, r in load_songs().iterrows()
            if r["id"].strip().isdigit() and r["file_name"] in files}


def audio_url(song_id):
    f = audio_files().get(song_id)
    return ui.file_url(f) if f else ""


def map_ids():
    # Songs with a map (map-based tabs use only these)
    return sorted(int(p.name[:2]) for p in RESULTS.glob("[0-9][0-9]_map.json"))


def quiz_ids():
    # Songs with a map and an audio file
    return [i for i in map_ids() if i in audio_files()]


def load_map(song_id):
    # Read when asked, so a map rebuilt by n8n shows without a restart
    return json.loads((RESULTS / f"{song_id:02d}_map.json").read_text(encoding="utf-8"))


def load_patterns():
    p = RESULTS / "patterns.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"songs": [], "choreo": []}


def check_layers(m):
    # True when the song has rows in layer_flags.csv or its map status is "Check layers"
    rows = []
    if FLAGS_CSV.exists():
        with open(FLAGS_CSV, newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if (r.get("song") or "").strip() == str(m["id"])]
    return bool(rows) or m.get("status") == "Check layers"


def clip_html(url, start, end=None):
    # A plain player with its own play button (nothing autoplays). The media fragment #t=start,end plays only that
    # part of the file, so no clip files are made. preload="metadata" loads the length, so it never shows 0:00 / 0:00.
    if not url:
        return '<p class="eo eo-muted">No audio file for this song.</p>'
    part = f"#t={start:.1f}" + ("" if end is None else f",{end:.1f}")
    return f'<audio controls preload="metadata" src="{ui.esc(url)}{part}"></audio>'


# ---------- Song view lists ----------

def moment_events(m):
    # The same up-to-15 moments EO-08 sends to Airtable (song_map.moment_rows), as events for the moments list
    out = []
    for r in moment_rows(m, ""):
        label = r["Moment"].split(" ", 2)[2]          # "02 0:48 Montuno starts" -> "Montuno starts"
        kind = UI_TYPE.get(r["Type"], r["Type"])
        if r["Type"] == "section" and label.lower().startswith("mambo"):
            kind = "mambo"
        if r["Type"] == "entry" and r["Detail"] == "coro":
            kind = "coro"
        out.append({"time": r["Time"], "type": kind, "label": label, "detail": r["Detail"]})
    return out


def standout_events(song_id, p):
    # This song's standouts from patterns.json (EO-10)
    s = next((s for s in p.get("songs", []) if s["id"] == song_id), {"standouts": []})
    kinds = {"stop": "break", "break": "break", "section:mambo": "mambo"}
    return [{"time": x["time"], "type": kinds.get(x["kind"], x["kind"]), "label": "Standout", "detail": x["reason"]}
            for x in s["standouts"]]


def choreo_events(m, p):
    # Ayhan's Choreo rows for this song (patterns.json), placed on the map's beats; Status "dropped" is hidden (EO-14)
    out = []
    for r in p.get("choreo", []):
        if r.get("song") != m["id"] or r.get("bar") is None or (r.get("status") or "").lower() == "dropped":
            continue
        t, _ = pt.choreo_time(m, r["bar"], r["count"])
        if t is not None:
            out.append({"time": t, "type": "choreo", "label": r["idea"] or "Choreo",
                        "detail": f"bar {r['bar']} count {r['count'] or '1'} · {r['move_idea'] or ''} · {r['status'] or ''}"})
    return out


def similar_text(song_id, p):
    s = next((s for s in p.get("songs", []) if s["id"] == song_id), {"similar": []})
    return " · ".join(f"#{x['id']:02d} {x['title']} ({x['reason']})" for x in s["similar"]) or "none yet"


# ---------- Practice log and weak songs ----------

def log_answer(tab, song, question, answer, right):
    # One row per answer: when, tab, song, question, answer, right (yes or no)
    new = not LOG_CSV.exists()
    LOG_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LOG_HEADER)
        w.writerow([datetime.now().isoformat(timespec="seconds"), tab, song, question, answer, "yes" if right else "no"])


def song_stats():
    # (answers per song, misses per song) from the log
    answers, misses = Counter(), Counter()
    if LOG_CSV.exists():
        with open(LOG_CSV, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                answers[int(r["song"])] += 1
                misses[int(r["song"])] += r["right"] == "no"
    return answers, misses


def pick_song(ids, rng=random):
    # Missed songs come back more often: weight 1 + 4 x misses / (answers + 1); a song never asked has weight 1
    answers, misses = song_stats()
    return rng.choices(ids, weights=[1 + 4 * misses[i] / (answers[i] + 1) for i in ids])[0]


def weakest(n=10):
    # Songs with misses, the highest share of misses first
    answers, misses = song_stats()
    return [s for _, _, s in sorted((-misses[s] / answers[s], -misses[s], s) for s in answers if misses[s])][:n]


def weak_md():
    answers, misses = song_stats()
    names = song_names()
    lines = [f"{k}. #{s:02d} {names.get(s, '')}: {misses[s]} of {answers[s]} missed" for k, s in enumerate(weakest(), 1)]
    return "\n".join(lines) or "No missed songs yet."


# ---------- Questions ----------

def song_length(song_id):
    # Map duration (measured) or the Spotify length in songs.csv (estimate; the file may differ a little)
    if (RESULTS / f"{song_id:02d}_map.json").exists():
        return load_map(song_id)["duration"]
    row = next((r for _, r in load_songs().iterrows() if r["id"].strip() == str(song_id)), None)
    mm, _, ss = (row["spotify_length"] if row is not None else "").partition(":")
    return 60 * int(mm) + int(ss) if mm.isdigit() and ss.isdigit() else 120


def name_question(rng=random):
    # Which song (Quiz): 10 random seconds of a song with audio, 4 titles to pick from
    names = song_names()
    song = pick_song(sorted(audio_files()), rng)
    start = round(rng.uniform(0, max(0, song_length(song) - CLIP_S - 5)), 1)
    others = rng.sample(sorted({n for i, n in names.items() if n != names[song]}), 3)
    choices = others + [names[song]]
    rng.shuffle(choices)
    return {"song": song, "start": start, "end": start + CLIP_S, "choices": choices, "answer": names[song],
            "answered": False}


def next_moments(m):
    # Real moments of the 4 answer types, late enough that 6 beats show before the stop
    return [e for e in m["events"] if e["type"] in TYPES and ui.beat_at(m, e["time"]) - HIDDEN >= 6]


def next_question(rng=random):
    # What comes next: a real moment from a map; the player stops 2 beats before it
    song = pick_song([i for i in quiz_ids() if next_moments(load_map(i))], rng)
    e = rng.choice(next_moments(load_map(song)))
    return {"song": song, "time": e["time"], "type": e["type"], "answered": False}


def flash_cards(m):
    # 7 cards per song from its map; "t" is where the answer's play button starts (lead_in, like the moments)
    n, clock = f"#{m['id']:02d}", ui.clock
    breaks = [e for e in m["events"] if e["type"] == "break"]
    entries = m.get("singer_entries") or []
    coro_turns = [x for c in m.get("call_response", []) for x in c["turns"] if x["who"] == "coro"]
    first_one = m["beats"][m["one_beat"]]
    bpm = m.get("bpm")

    def card(q, a, t):
        return {"song": m["id"], "q": f"{n}: {q}", "a": a, "t": ui.lead_in(m, t) if t else 0.0}

    b, x = (breaks or [None])[0], (entries or [None])[0]
    cards = [
        card("on which count is the first break?",
             f"on {b['count']}, bar {b['bar']} ({clock(b['time'])})" if b else "no breaks in the map", b and b["time"]),
        card("when does the first vocal come in?",
             f"{clock(x['time'])}, bar {x['bar']} count {x['count']} ({x['who']})" if x else "no vocal in the map",
             x and x["time"]),
        card("in which bar does the mambo start?",
             f"bar {ui.bar_count(m, m['mambo_at'])[0]} ({clock(m['mambo_at'])})" if m.get("mambo_at") is not None
             else "no mambo section in the map (section labels are guesses)", m.get("mambo_at")),
        card("how many breaks (stops and rhythm breaks)?", f"{m['breaks']} (event types are guesses)", b and b["time"]),
        card("what is the shape of the song?", pt.shape(m) + " (section labels are guesses)", None),
        card("how long is the usual coro turn?",
             f"every {m['usual_turns']['coro']} counts (median, measured)" if m["usual_turns"].get("coro")
             else "no coro turns in the map", coro_turns[0]["start"] if coro_turns else None),
        card("which tempo group is it?",
             f"{pt.tempo_group(bpm)} ({bpm} BPM, measured)" if bpm else "BPM unknown", first_one),
    ]
    return cards


def flash_question(rng=random):
    song = pick_song([i for i in quiz_ids()], rng)
    return dict(rng.choice(flash_cards(load_map(song))), answered=False)
