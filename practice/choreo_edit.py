"""EO-14 edit choreo ideas from the Song tab: add, edit and drop one row of the Airtable Choreo table.

Decisions (Ayhan, 9 Dec): rows go straight to the Choreo table; Drop sets Status "dropped" (hidden in the app, never a
real delete); bar and count come from "Use current spot" and stay editable.
Every write sends typecast true, so Airtable adds the "dropped" choice to Status on the first Drop.
After each write, that row in data/results/patterns.json ("choreo" list, keyed by its record id "rec") is added or
changed, so the app shows it at once with no extra API call. API calls: 1 per save or drop, plus 1 the first time a
song is saved after the app starts (its Songs record id). No AIRTABLE_TOKEN or AIRTABLE_BASE_ID: nothing is sent or
written, every function says "Airtable not set up".
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # repo root (practice/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "practice"))
import patterns as pt                            # EO-10: CHOREO_TABLE, choreo_time, parse_count, sorted_choreo
from song_map import SONGS_TABLE, Airtable, make_send, play_link   # EO-08: the Airtable helpers and the link rule
from ui.components import lead_in                # play links start one 8-count early (same as the moments)

PATTERNS = ROOT / "data" / "results" / "patterns.json"
STATUSES = ["idea", "tried", "set"]              # the Status choices the form offers
DROPPED = "dropped"                              # Drop sets this Status (Airtable adds the choice: typecast true)
NOT_SET_UP = "Airtable not set up (AIRTABLE_TOKEN or AIRTABLE_BASE_ID is empty in .env): nothing saved."
SONG_RECORDS = {}                                # song id -> Songs record id, looked up once per run


def connect(token=None, base=None, send=None):
    # An Airtable from .env (or the values given), or None when the token or the base is empty
    token = os.getenv("AIRTABLE_TOKEN", "") if token is None else token
    base = os.getenv("AIRTABLE_BASE_ID", "") if base is None else base
    return Airtable(base, send or make_send(token)) if token and base else None


def check(row, m):
    # "" when the row can be saved, else why not (checked before any API call)
    if not str(row.get("idea") or "").strip():
        return "Give the idea a name."
    try:
        bar = float(row.get("bar"))
    except (TypeError, ValueError):
        bar = 0.5                                # no number: refused below
    if bar != int(bar) or bar < 1:
        return "Bar must be a whole number, 1 or more."
    if not str(row.get("count") or "").strip() or pt.parse_count(row["count"]) is None:
        return 'Count must be 1 to 8, with or without "&" (for example 5 or 4&).'
    if row.get("status") not in STATUSES:
        return f"Status must be one of {', '.join(STATUSES)}."
    t, why = pt.choreo_time(m, int(bar), str(row["count"]).strip())
    return why if t is None else ""


def song_record(at, song_id):
    # The Songs record id where {ID} = song_id (1 call the first time, then from SONG_RECORDS); None when there is none
    if at is None:
        return None
    if song_id not in SONG_RECORDS:
        found = at.find(SONGS_TABLE, f"{{ID}}={int(song_id)}", ["ID"])
        if not found:
            return None
        SONG_RECORDS[song_id] = found[0]["id"]
    return SONG_RECORDS[song_id]


def keep_row(row, patterns_json=None):
    # Add or change this row (by its record id "rec") in patterns.json's "choreo" list
    path = Path(patterns_json or PATTERNS)
    p = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"songs": [], "choreo": []}
    rows = [r for r in p.get("choreo", []) if r.get("rec") != row["rec"]]
    p["choreo"] = pt.sorted_choreo(rows + [row])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(p, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def save(at, row, m, record_id=None, base_url=None, patterns_json=None):
    # Create (no record_id) or update one Choreo record of song m. row: idea, move_idea, bar, count, status.
    # Returns (record id, message); the record id is None when nothing was saved.
    if at is None:
        return None, NOT_SET_UP
    why = check(row, m)
    if why:
        return None, f"Not saved: {why}"
    base_url = os.getenv("APP_BASE_URL", "") if base_url is None else base_url
    bar, count = int(float(row["bar"])), str(row["count"]).strip()
    t, _ = pt.choreo_time(m, bar, count)
    play = play_link(base_url, m["id"], lead_in(m, t))
    try:
        song_rec = song_record(at, m["id"])
        if song_rec is None:
            return None, f"Not saved: song {m['id']} has no Songs row in Airtable (run the map step first)."
        fields = {"Idea": row["idea"].strip(), "Song": [song_rec], "Bar": bar, "Count": count,
                  "Move idea": (row.get("move_idea") or "").strip(), "Status": row["status"], "Play": play or None}
        if record_id:
            body = {"records": [{"id": record_id, "fields": fields}], "typecast": True}
            rec = at.call("PATCH", pt.CHOREO_TABLE, body=body)["records"][0]["id"]
        else:
            body = {"records": [{"fields": fields}], "typecast": True}
            rec = at.call("POST", pt.CHOREO_TABLE, body=body)["records"][0]["id"]
    except RuntimeError as e:   # make_send's messages never hold the token
        return None, f"Not saved: {e}"
    keep_row({"idea": fields["Idea"], "song": m["id"], "bar": bar, "count": count, "move_idea": fields["Move idea"],
              "status": row["status"], "play": play, "rec": rec}, patterns_json)
    return rec, f"Saved: bar {bar} count {count} · {fields['Idea']} ({'updated' if record_id else 'new'})."


def drop(at, record_id, patterns_json=None):
    # Status "dropped" on one Choreo record (never a real delete). Returns (record id, message)
    if at is None:
        return None, NOT_SET_UP
    if not record_id:
        return None, "Pick an idea to drop first."
    try:
        at.call("PATCH", pt.CHOREO_TABLE, body={"records": [{"id": record_id, "fields": {"Status": DROPPED}}],
                                                "typecast": True})
    except RuntimeError as e:
        return None, f"Not dropped: {e}"
    path = Path(patterns_json or PATTERNS)
    old = json.loads(path.read_text(encoding="utf-8")).get("choreo", []) if path.exists() else []
    row = next((r for r in old if r.get("rec") == record_id), None)
    if row:
        keep_row(dict(row, status=DROPPED), patterns_json)
    return record_id, "Dropped. Bring it back in Airtable."


def song_ideas(song_id, p):
    # This song's ideas that can be edited here (not dropped, with a record id), from patterns.json
    return [r for r in p.get("choreo", []) if r.get("song") == song_id and r.get("rec")
            and (r.get("status") or "").lower() != DROPPED]
