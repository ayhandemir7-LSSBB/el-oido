"""EO-08 song map: everything about one song in one map (two files), plus Airtable rows with play links.

Files (no new analysis): reads NN_beats.json and NN_layers.json (EO-05), NN_events.json (EO-06), NN_sections.json
(EO-07), data/songs.csv and Ayhan's review CSVs. Writes data/results/NN_map.json and data/results/NN_map.md.
  - Reviews: EO-06 and EO-07 apply their review CSVs when they run. Rows they have not applied yet (written after
    that run) are applied here: an events "wrong" row drops the event, a "missed" row adds it (events.apply_review);
    sections_review.csv rows replace the section list when the sections file holds other starts or labels.
  - Layer spans (when each lane plays): EO-06/EO-07 save no lane activity, so they are measured here with the
    src/layers.py helpers: a frame plays above layers.ACTIVE_DB (-30 dB) of the full song's loud level; gaps
    under 1 bar are merged.
  - Levels (EO-13): one value per 8-count per lane, from the same lane RMS (each lane is decoded once): the lane's RMS
    in that bar in dB against its own LEVEL_PERCENTILE (95th) percentile frame RMS, + LEVEL_DB, / LEVEL_DB, clipped to
    0..1 and rounded to 2 (1 = the lane's own loud level, 0 = LEVEL_DB or more under it). Bars = components.bar_starts
    plus the song's end as the last end. Spans and levels are the measurements of this step (labelled measured);
    levels are not sent to Airtable.
  - Play links: APP_BASE_URL/?song=N&t=start, start = practice/ui/components.lead_in (the "1" of the 8-count
    before the moment's own 8-count).
  - Sections (D22): neighbouring sections with the same label become one section (practice/ui/components.merged_sections)
    in map.json, map.md and the Moments; NN_sections.json stays raw. lead_instruments keeps one row per raw part.
Airtable (optional, decision D18; empty AIRTABLE_TOKEN = SKIP): reads this song's Songs row and Moments first
(their Notes go into map.json, Notes are never written), then upserts the Songs row and at most 15 Moments.
Writes only when the rows changed (hash in data/airtable_sync.csv) or with --force. All HTTP goes through send().
"""
import argparse
import csv
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "practice"))
import beats as bt
import events as ev
import layers
import sections as sc
from split_local import find_audio
from ui.components import bar_starts, lead_in, merged_sections   # same start rule, bars and section blocks as the app

RESULTS = ROOT / "data" / "results"
SONGS_CSV = ROOT / "data" / "songs.csv"
EVENTS_CSV = ROOT / "data" / "events_review.csv"       # Ayhan's verdicts (read only)
SECTIONS_CSV = ROOT / "data" / "sections_review.csv"   # Ayhan's verdicts (read only)
SYNC_CSV = ROOT / "data" / "airtable_sync.csv"         # one hash per song: what was last written to Airtable

API = "https://api.airtable.com/v0"
SONGS_TABLE = "tblIRMDHp7aWDtygT"
MOMENTS_TABLE = "tblnmMH0DoWtOxhhS"
BATCH = 10            # Airtable takes at most 10 records per call
MIN_GAP_S = 0.2       # at most 5 calls per second
MAX_MOMENTS = 15      # per song (Free plan: 1,000 records)
LEVEL_DB = 18         # levels: 0 = this many dB or more under the lane's own loud level (EO-13)
LEVEL_PERCENTILE = 95 # levels: a lane's own loud level = this percentile of its frame RMS
MOMENT_TYPES = ["section", "entry", "stop", "break", "bass_out", "hit", "roll"]   # the Type options in Airtable
UI_TYPE = {"stop": "break", "break": "break", "hit": "hit"}   # practice app types; others keep their type
WORDS = {"stop": "stop", "break": "break", "bass_out": "bass out", "hit": "hit", "roll": "roll"}   # map.md words


# ---------- Small helpers ----------

def clock(seconds):
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


def play_link(base_url, song_id, t=None):
    # Practice app link; empty when APP_BASE_URL is empty
    if not base_url:
        return ""
    return f"{base_url.rstrip('/')}/?song={song_id}" + ("" if t is None else f"&t={t}")


def song_info(song_id, songs_csv=SONGS_CSV):
    # (title, artist) from songs.csv
    with open(songs_csv, newline="", encoding="utf-8") as f:
        row = next((r for r in csv.DictReader(f) if (r.get("id") or "").strip() == str(song_id)), None)
    if row is None:
        raise RuntimeError(f"song {song_id}: id not found in data/songs.csv")
    return row["title"], row["artist"]


def status(missing, flagged, unsure):
    # In progress (earlier file missing) > Check layers (flagged) > 1 unsure > Map ready
    return "In progress" if missing else "Check layers" if flagged else "1 unsure" if unsure else "Map ready"


# ---------- Ayhan's reviews (only rows EO-06/EO-07 have not applied yet) ----------

def apply_event_review(song_id, events, rejected, grid, reviews_csv=EVENTS_CSV):
    # Returns (events, rejected, rows applied here). A "wrong" row is done when EO-06 already rejected an event of
    # that type within one beat; a "missed" row is done when an event of Ayhan's of that type sits at that time.
    beat_len = float(np.median(np.diff(grid[0])))
    todo = []
    for r in ev.read_reviews(song_id, reviews_csv):
        verdict, kind = (r.get("verdict") or "").strip().lower(), (r.get("type") or "").strip()
        try:
            t = float(r.get("time") or "")
        except ValueError:
            continue
        if verdict == "wrong" and not any(e["type"] == kind and abs(e["time"] - t) <= beat_len for e in rejected):
            todo.append(r)
        if verdict == "missed" and not any(e["source"] == "ayhan" and e["type"] == kind and abs(e["time"] - t) < 0.01
                                           for e in events):
            todo.append(r)
    new_events, dropped = ev.apply_review(events, todo, beat_len, grid)
    added = len(new_events) - (len(events) - len(dropped))   # rows that matched nothing change nothing
    return new_events, rejected + dropped, len(dropped) + added


def apply_section_review(song_id, sec, beats, one_beat, review_csv=SECTIONS_CSV):
    # Returns (sections, applied here). Same rule as EO-07: Ayhan's rows are the section list once a song has a verdict.
    review = sc.read_review(song_id, review_csv)
    if not review:
        return sec["sections"], False
    n_bars = sec["bars"]
    fixed = {min(max(s - 1, 0), n_bars - 1): label for s, label in review}   # bar number -> index, as in EO-07
    fixed[0] = fixed.pop(min(fixed))   # the first section starts at bar 1
    if [(s["start_bar"] - 1, s["label"]) for s in sec["sections"]] == sorted(fixed.items()):
        return [dict(s, source="review") for s in sec["sections"]], False   # EO-07's file already matches the review
    starts = sorted(fixed)

    def bar_time(k):
        return round(float(beats[one_beat + 8 * k]), 3) if k < n_bars else sec["duration"]

    def old_lead(k):
        # Lead instrument of EO-07's section at that bar (measured on its own section)
        return next((s["lead_instrument"] for s in sec["sections"] if s["start_bar"] - 1 <= k < s["end_bar"]), "none")

    out = []
    for i, k in enumerate(starts):
        k_end = starts[i + 1] if i + 1 < len(starts) else n_bars
        out.append({"start": 0.0 if i == 0 else bar_time(k), "end": bar_time(k_end), "start_bar": k + 1,
                    "end_bar": k_end, "label": fixed[k], "confidence": 1.0, "lead_instrument": old_lead(k),
                    "source": "review"})
    return out, True


# ---------- Layer spans (measured with the layers.py helpers) ----------

def spans(active, frame_s, min_gap_s):
    # [[start, end], ...] in seconds of the True runs of active; gaps under min_gap_s are merged
    edges = np.diff(np.concatenate([[0], np.asarray(active, dtype=int), [0]]))
    out = []
    for a, b in zip(np.where(edges == 1)[0], np.where(edges == -1)[0]):
        if out and a * frame_s - out[-1][1] < min_gap_s:
            out[-1][1] = b * frame_s
        else:
            out.append([a * frame_s, b * frame_s])
    return [[round(float(s), 2), round(float(e), 2)] for s, e in out]


def lane_levels(rms, bars):
    # One level per 8-count (bars = start times, then the song's end): the lane's RMS in that bar in dB against its
    # own LEVEL_PERCENTILE frame RMS, + LEVEL_DB, / LEVEL_DB, clipped to 0..1 and rounded to 2
    ref = max(float(np.percentile(rms, LEVEL_PERCENTILE)), 1e-10) if len(rms) else 1e-10
    frame_s = layers.HOP / layers.SR
    out = []
    for a, b in zip(bars[:-1], bars[1:]):
        part = rms[int(a / frame_s):max(int(b / frame_s), int(a / frame_s) + 1)]
        level = float(np.sqrt(np.mean(part ** 2))) if len(part) else 0.0
        db = 20 * np.log10(max(level, 1e-10) / ref)
        out.append(round(float(np.clip((db + LEVEL_DB) / LEVEL_DB, 0, 1)), 2))
    return out


def layer_spans(song_id, lanes, bar_len, bars):
    # (spans, levels). A lane plays where its frame RMS is above layers.ACTIVE_DB of the full song's loud level (the
    # EO-05 rule); levels per 8-count come from the same RMS (lane_levels), so each lane is decoded once
    loud = layers.loud_level(layers.frame_rms(layers.load_mono(find_audio(song_id))))
    on = loud * 10 ** (layers.ACTIVE_DB / 20)
    out_spans, out_levels = {}, {}
    for lane, files in lanes.items():
        rms = sc.lane_rms(files)
        out_spans[lane] = spans(rms > on, layers.HOP / layers.SR, bar_len)
        out_levels[lane] = lane_levels(rms, bars)
    return out_spans, out_levels


# ---------- The map ----------

def input_paths(song_id):
    return {"beats (EO-05)": bt.result_path(song_id), "layers (EO-05)": layers.result_path(song_id),
            "events (EO-06)": ev.result_path(song_id), "sections (EO-07)": sc.result_path(song_id)}


def merge_sections(parts):
    # D22: neighbouring sections with the same label become one section (the practice app's merged_sections).
    # The block keeps its first part's fields (lead, confidence, source) and ends where its last part ends.
    blocks = merged_sections({"sections": [dict(s, name=s["label"]) for s in parts]})
    for s in blocks:
        s["end_bar"] = next(p["end_bar"] for p in parts if p["end"] == s["end"])
    return blocks


def build_map(song_id, notes, base_url, events_csv=EVENTS_CSV, sections_csv=SECTIONS_CSV):
    b, lay, evs, sec = [json.loads(p.read_text(encoding="utf-8")) for p in input_paths(song_id).values()]
    title, artist = song_info(song_id)
    grid = (b["beats"], b["counts"], b["one_beat"])
    bar_len = 8 * float(np.median(np.diff(b["beats"])))
    events, rejected, n_event_fixes = apply_event_review(song_id, evs["events"], evs["rejected"], grid, events_csv)
    parts, sections_fixed = apply_section_review(song_id, sec, b["beats"], b["one_beat"], sections_csv)
    sections = merge_sections(parts)   # D22: one section per run of the same label
    bars = list(bar_starts(b)) + [sec["duration"]]   # EO-13: every 8-count from the first "1", then the song's end
    lane_spans, levels = layer_spans(song_id, lay["lanes"], bar_len, bars)
    entries = sec["singer_entries"]

    # Events for the practice app: its 4 types where they fit, the original type in detail and in kind
    ui_events = []
    for e in events:
        bar, count = ev.place(*grid, e["time"])   # placed again on today's "1"
        ui_events.append({"time": e["time"], "type": UI_TYPE.get(e["type"], e["type"]), "label": e["label"],
                          "detail": f"{e['type']}: {e['detail']}", "kind": e["type"], "bar": int(bar), "count": count,
                          "strength": e["strength"], "lanes": e["lanes"], "source": e["source"]})
    for s in sections:
        if s["label"] == "mambo":
            ui_events.append({"time": s["start"], "type": "mambo", "label": "Mambo starts", "kind": "section",
                              "detail": f"section: mambo, lead: {s['lead_instrument']}"})
    for x in entries:
        if x["who"] == "coro":
            ui_events.append({"time": x["time"], "type": "coro", "label": "Coro comes in", "kind": "entry",
                              "detail": "entry: coro"})
    ui_events.sort(key=lambda e: e["time"])

    m = {
        "id": song_id, "title": title, "artist": artist, "duration": sec["duration"], "bpm": b["bpm_median"],
        "one_confirmed": b["one_source"] in ("tap", "shift"), "one_source": b["one_source"], "one_unsure": b["unsure"],
        "beats": b["beats"], "counts": b["counts"], "one_beat": b["one_beat"],
        "sections": sections,
        "lead_instruments": [{"start_bar": s["start_bar"], "section": s["label"], "lead": s["lead_instrument"]}
                             for s in parts],   # one row per raw part: a lead change inside a block stays visible
        "events": ui_events, "rejected_events": rejected,
        "singer_entries": entries, "call_response": sec["call_response"], "usual_turns": sec["usual_turns"],
        "layers": lane_spans, "levels": levels,
        "mix_lanes": lay["mix_lanes"], "layer_files": lay["lanes"], "check_layers": lay["check_layers"],
        "first_vocal": entries[0]["time"] if entries else None,
        "mambo_at": next((s["start"] for s in sections if s["label"] == "mambo"), None),
        "breaks": sum(e["type"] == "break" for e in ui_events),   # full stops and rhythm breaks
        "status": status([], lay["check_layers"], b["unsure"]),
        "steps": {"beats": True, "layers": True, "events": True, "sections": True, "map": True},
        "reviews_applied_here": {"event_rows": n_event_fixes, "sections": sections_fixed},
        "notes": notes, "play": play_link(base_url, song_id),
        "labels": ("beats, BPM, event times, singer entries, turns, layer spans and levels are measured; section labels, event "
                   "types and strength are guesses unless source is review or ayhan; notes are Ayhan's (Airtable)"),
    }
    m["moments"] = moment_rows(m, base_url)
    return m


def moment_rows(m, base_url):
    # The Airtable Moments rows: section starts, then singer entries, then the strongest events; at most 15
    bad = sorted({e["kind"] for e in m["events"]} - set(MOMENT_TYPES))
    if bad:
        raise RuntimeError(f"song {m['id']}: event type {bad} has no Airtable Type option {MOMENT_TYPES}")
    picks = [("section", s["start"], f"{s['label'].capitalize()} starts", f"lead: {s['lead_instrument']}", None, "")
             for s in m["sections"]]
    picks += [("entry", x["time"], f"{x['who'].capitalize()} comes in", x["who"], None, x["who"])
              for x in m["singer_entries"]]
    strongest = sorted((e for e in m["events"] if e["kind"] not in ("section", "entry")), key=lambda e: -e["strength"])
    picks += [(e["kind"], e["time"], e["label"], e["detail"], e["strength"], ", ".join(e["lanes"])) for e in strongest]
    rows = {}
    for kind, t, label, detail, power, lanes in picks:
        bar, count = ev.place(m["beats"], m["counts"], m["one_beat"], t)
        key = f"{m['id']:02d}-{bar}-{count}-{kind}"   # e.g. 02-33-4&-hit
        if key not in rows:
            rows[key] = {"Moment": f"{m['id']:02d} {clock(t)} {label}", "Key": key, "Song ID": m["id"],
                         "Time": round(float(t), 3), "Bar": int(bar), "Count": count, "Type": kind, "Detail": detail,
                         "Strength": power, "Lanes": lanes, "Play": play_link(base_url, m["id"], lead_in(m, t))}
        if len(rows) == MAX_MOMENTS:
            break
    return sorted(rows.values(), key=lambda r: r["Time"])


def songs_row(m):
    # The Airtable Songs row (Notes and the Moments link are never written; Last built is added when writing)
    return {"Song": f"{m['id']:02d} {m['title']}", "ID": m["id"], "Title": m["title"], "Artist": m["artist"],
            "BPM": m["bpm"], "Length": m["duration"], "First vocal": m["first_vocal"], "Mambo at": m["mambo_at"],
            "Breaks": m["breaks"], "Status": m["status"], "1 confirmed": m["one_confirmed"], "Play": m["play"] or None}


def map_md(m):
    # Readable count map: one line per 8-count, (2) and (6) marked, each event and singer entry at its count
    first_bar = (0 - m["one_beat"]) // 8 + 1
    last_bar = (len(m["beats"]) - 1 - m["one_beat"]) // 8 + 1
    items = {}
    for e in m["events"]:
        if e["kind"] in WORDS:
            items.setdefault(e["bar"], []).append((e["time"], f"{WORDS[e['kind']]} on {e['count']}"))
    for x in m["singer_entries"]:
        bar, count = ev.place(m["beats"], m["counts"], m["one_beat"], x["time"])
        items.setdefault(bar, []).append((x["time"], f"{x['who']} in on {count}"))
    heads = {first_bar if i == 0 else s["start_bar"]: s for i, s in enumerate(m["sections"])}   # first one on line 1
    one = "confirmed" if m["one_confirmed"] else "unsure"
    lines = [f"# {m['id']:02d} {m['title']} · {m['artist']}", "",
             f"BPM {m['bpm']} (measured) · length {clock(m['duration'])} · \"1\" {one} ({m['one_source']}) · "
             f"status {m['status']}",
             f"First vocal: {clock(m['first_vocal']) if m['first_vocal'] is not None else 'none'} · mambo at: "
             f"{clock(m['mambo_at']) if m['mambo_at'] is not None else 'none'} · breaks: {m['breaks']}",
             f"Call and response: {m['usual_turns'].get('text', 'none')}",
             f"Notes: {m['notes'].get('song') or 'none'}", "",
             "One line per 8-count: bar | counts, (2) and (6) marked | what happens at which count (& = between counts)."]
    for bar in range(first_bar, last_bar + 1):
        if bar in heads:
            s = heads[bar]
            lines += ["", f"## {s['label']} · bars {s['start_bar']}-{s['end_bar']} · {clock(s['start'])} · "
                          f"lead: {s['lead_instrument']}"]
        what = " · ".join(text for _, text in sorted(items.get(bar, [])))
        lines.append(f"{bar} | 1 (2) 3 4 5 (6) 7 8 | {what}".rstrip())
    moment_notes = m["notes"].get("moments") or {}
    if moment_notes:
        lines += ["", "## Notes on moments"] + [f"- {k}: {v}" for k, v in sorted(moment_notes.items())]
    return "\n".join(lines) + "\n"


# ---------- Airtable ----------

def make_send(token):
    # The real HTTP call: Bearer token, at most 5 calls per second. Errors never hold the token.
    last = [0.0]

    def send(method, url, params=None, body=None):
        wait = MIN_GAP_S - (time.monotonic() - last[0])
        if wait > 0:
            time.sleep(wait)
        last[0] = time.monotonic()
        table = url.rsplit("/", 1)[-1]
        try:
            r = requests.request(method, url, params=params, json=body, timeout=30,
                                 headers={"Authorization": f"Bearer {token}"})
        except requests.RequestException as e:
            # Only the error's name: its text can quote the header, and so the token
            raise RuntimeError(f"Airtable {method} {table}: {type(e).__name__}") from None
        if r.status_code >= 400:
            raise RuntimeError(f"Airtable {method} {table}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()
    return send


class Airtable:
    # One base; counts every API call. send(method, url, params, body) -> dict (a fake one in the checks)
    def __init__(self, base, send):
        self.base, self.send, self.calls = base, send, 0

    def call(self, method, table, params=None, body=None):
        self.calls += 1
        return self.send(method, f"{API}/{self.base}/{table}", params, body)

    def find(self, table, formula, fields):
        records, offset = [], None
        while True:
            params = {"filterByFormula": formula, "fields[]": fields, "pageSize": 100}
            if offset:
                params["offset"] = offset
            page = self.call("GET", table, params)
            records += page.get("records", [])
            offset = page.get("offset")
            if not offset:
                return records

    def upsert(self, table, merge_on, rows):
        out = []
        for i in range(0, len(rows), BATCH):
            body = {"performUpsert": {"fieldsToMergeOn": [merge_on]}, "typecast": False,
                    "records": [{"fields": r} for r in rows[i:i + BATCH]]}
            out += self.call("PATCH", table, body=body).get("records", [])
        return out

    def delete(self, table, ids):
        for i in range(0, len(ids), BATCH):
            self.call("DELETE", table, params={"records[]": ids[i:i + BATCH]})


def read_airtable(at, song_id):
    # This song's Songs row and Moments (record id, Key, Notes)
    song = at.find(SONGS_TABLE, f"{{ID}}={song_id}", ["ID", "Notes"])
    moments = at.find(MOMENTS_TABLE, f"{{Song ID}}={song_id}", ["Key", "Notes"])
    return (song[0] if song else None), moments


def notes_of(song_rec, moment_recs):
    return {"song": (song_rec or {}).get("fields", {}).get("Notes", ""),
            "moments": {r["fields"]["Key"]: r["fields"]["Notes"] for r in moment_recs
                        if r["fields"].get("Key") and (r["fields"].get("Notes") or "").strip()}}


def rows_hash(m):
    return hashlib.sha256(json.dumps([songs_row(m), m["moments"]], sort_keys=True).encode()).hexdigest()[:16]


def read_sync(sync_csv):
    if not Path(sync_csv).exists():
        return {}
    with open(sync_csv, newline="", encoding="utf-8") as f:
        return {r["song_id"]: r["hash"] for r in csv.DictReader(f)}


def write_sync(sync_csv, song_id, h):
    # Replace this song's row only
    rows = read_sync(sync_csv)
    rows[str(song_id)] = h
    with open(sync_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["song_id", "hash"])
        w.writerows(sorted(rows.items(), key=lambda r: int(r[0])))


def write_airtable(at, m, moment_recs, sync_csv):
    # Upsert the Songs row (on ID) and the Moments (on Key), then remove old Moments of this song
    song = dict(songs_row(m), **{"Last built": datetime.now().astimezone().isoformat(timespec="seconds")})
    song_rec = at.upsert(SONGS_TABLE, "ID", [song])[0]
    at.upsert(MOMENTS_TABLE, "Key", [dict(r, Play=r["Play"] or None, Song=[song_rec["id"]]) for r in m["moments"]])
    keys = {r["Key"] for r in m["moments"]}
    old = [r for r in moment_recs if r["fields"].get("Key") not in keys]
    kept = [r for r in old if (r["fields"].get("Notes") or "").strip()]
    at.delete(MOMENTS_TABLE, [r["id"] for r in old if r not in kept])
    print(f"   Airtable: Songs row {m['id']} and {len(keys)} Moments written; "
          f"{len(old) - len(kept)} old Moments removed")
    for r in kept:
        print(f"   Airtable: kept old Moment {r['fields'].get('Key')} (it has Ayhan's note)")
    write_sync(sync_csv, m["id"], rows_hash(m))


# ---------- One song ----------

def map_path(song_id, results_dir=RESULTS, ext="json"):
    return Path(results_dir) / f"{song_id:02d}_map.{ext}"


def run(song_id, force=False, results_dir=RESULTS, token=None, base=None, base_url=None, send=None,
        sync_csv=SYNC_CSV, events_csv=EVENTS_CSV, sections_csv=SECTIONS_CSV):
    # token, base, base_url: None = from the environment (.env). send: None = the real HTTP call.
    token = os.getenv("AIRTABLE_TOKEN", "") if token is None else token
    base = os.getenv("AIRTABLE_BASE_ID", "") if base is None else base
    base_url = os.getenv("APP_BASE_URL", "") if base_url is None else base_url
    at = Airtable(base, send or make_send(token)) if token and base else None
    if not token:
        print("Airtable: SKIP (no AIRTABLE_TOKEN)")
    elif not base:
        print("Airtable: SKIP (no AIRTABLE_BASE_ID)")
    if not base_url:
        print("WARNING: APP_BASE_URL is empty, play links stay empty")
    out_json, out_md = map_path(song_id, results_dir), map_path(song_id, results_dir, "md")
    try:
        if out_json.exists() and not force:
            print(f"SKIP song {song_id}: {out_json.name} exists")
            m = json.loads(out_json.read_text(encoding="utf-8"))
            if at and read_sync(sync_csv).get(str(song_id)) != rows_hash(m):
                write_airtable(at, m, read_airtable(at, song_id)[1], sync_csv)   # rows not written yet
            elif at:
                print(f"   Airtable: SKIP song {song_id} (rows unchanged)")
            return

        missing = [name for name, p in input_paths(song_id).items() if not p.exists()]
        if missing:
            if at:   # the song still gets a Songs row, status In progress
                title, artist = song_info(song_id)
                at.upsert(SONGS_TABLE, "ID", [{"Song": f"{song_id:02d} {title}", "ID": song_id, "Title": title,
                                               "Artist": artist, "Status": status(missing, False, False),
                                               "Play": play_link(base_url, song_id) or None,
                                               "Last built": datetime.now().astimezone().isoformat(timespec="seconds")}])
            raise RuntimeError(f"no {', '.join(missing)} file for song {song_id}; map not built (status In progress)")

        # Notes: Airtable first; without Airtable (or when it fails) keep the notes of the earlier map
        song_rec, moment_recs, failed = None, [], False
        if at:
            try:
                song_rec, moment_recs = read_airtable(at, song_id)
            except RuntimeError as e:   # make_send's messages never hold the token
                print(f"Airtable: ERROR {e}; files are still built, nothing written to Airtable")
                failed = True
        if at and not failed:
            notes = notes_of(song_rec, moment_recs)
        elif out_json.exists():
            notes = json.loads(out_json.read_text(encoding="utf-8")).get("notes", {"song": "", "moments": {}})
        else:
            notes = {"song": "", "moments": {}}
        m = build_map(song_id, notes, base_url, events_csv, sections_csv)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
        out_md.write_text(map_md(m), encoding="utf-8")
        r = m["reviews_applied_here"]
        print(f"   {len(m['sections'])} sections, {len(m['events'])} events, {len(m['moments'])} moments, "
              f"lanes {list(m['layers'])}; status {m['status']}")
        print(f"   review rows applied here (not yet by EO-06/EO-07): events {r['event_rows']}, sections {r['sections']}")
        if at and not failed and (force or read_sync(sync_csv).get(str(song_id)) != rows_hash(m)):
            write_airtable(at, m, moment_recs, sync_csv)
        elif at and not failed:
            print(f"   Airtable: SKIP song {song_id} (rows unchanged)")
        print(f"DONE song {song_id}: {out_json.name}, {out_md.name}")
    finally:
        if at:
            print(f"Airtable: {at.calls} API calls this run (Free plan: 1,000 per month)")


def main():
    parser = argparse.ArgumentParser(description="EO-08 song map for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="rebuild the map and write Airtable anyway")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        run(args.id, args.force)
    except SystemExit:
        raise
    except Exception as e:
        print(f"ERROR song {args.id}: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
