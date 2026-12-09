"""EO-10 patterns: what repeats across songs, what stands out in each song, and play links for Ayhan's Choreo rows.

Input: every data/results/NN_map.json (Ayhan's Notes are already inside). No audio and no new analysis: only the
maps' own fields (bpm, duration, first_vocal, mambo_at, sections, events, usual_turns, beats).
Sections (D22): neighbouring sections with the same label count as one (practice/ui/components.merged_sections).
Output: data/results/patterns.json and data/results/patterns.md. No timestamps: the same maps give the same bytes.
Airtable (optional, decision D20; empty AIRTABLE_TOKEN = SKIP): reads Songs and Choreo, writes the 4 Songs fields
(Tempo group, Shape, Similar songs, Standouts) only on rows whose values changed, and fills Choreo Play only where it
is empty. It never creates or changes tables or fields and never writes another Choreo field.
The one cross-song step: it recomputes every time (no --id, no SKIP).
"""
import argparse
import json
import os
import statistics
import sys
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "practice"))
from song_map import BATCH, SONGS_TABLE, Airtable, make_send, play_link   # EO-08 helpers (same link rule)
from ui.components import bar_count, clock, lead_in, merged_sections     # D7 play start; D22 section blocks

RESULTS = ROOT / "data" / "results"
CHOREO_TABLE = "tblevYIKrCzNAbt1d"
SONG_FIELDS = ["Tempo group", "Shape", "Similar songs", "Standouts"]   # the only Songs fields written here
NEEDED = ["id", "title", "bpm", "duration", "beats", "one_beat", "sections", "events", "usual_turns",
          "first_vocal", "mambo_at"]

# ---------- Thresholds: all guesses, change them here ----------
SLOW_BELOW = 170      # guess: under 170 bpm is slow
FAST_ABOVE = 195      # guess: above 195 bpm is fast; 170 to 195 is medium
ROUGH_OFF = 1         # guess: a usual turn more than 1 count away from both 4 and 8 is "rough"
SIMILAR = 3           # similar songs per song (fewer when fewer maps exist)
SHAPE_BONUS = 10      # guess: the same shape counts like 10 bpm closer
BREAK_WEIGHT = 1      # guess: each break more or fewer counts like 1 bpm further
MAX_STANDOUTS = 5     # per song
MIN_STANDOUTS = 2     # every song shows at least this many (its rarest), when it has them
RARE_SHARE = 0.5      # guess: a kind of moment is rare when at most half of the songs have it
WIDE_BPM = 10         # not used since 9 Dec: wide BPM range came from beat-tracking wobble (kept for the thresholds note)


# ---------- One song ----------

def load_maps(results_dir):
    # Every NN_map.json; a bad one prints a clear message and the others go on
    maps = []
    for p in sorted(Path(results_dir).glob("[0-9][0-9]_map.json")):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
            missing = [k for k in NEEDED if k not in m]
            if missing:
                raise ValueError(f"fields missing: {missing}")
        except Exception as e:
            print(f"ERROR {p.name}: {e}; this song is left out, the others go on")
            continue
        try:
            patterns([m], "")   # a trial run on this map alone: a bad value shows up here, not in the full run
            maps.append(m)
        except Exception as e:
            print(f"ERROR song {m['id']} ({p.name}): {type(e).__name__} {e}; this song is left out, the others go on")
    return sorted(maps, key=lambda m: m["id"])


def tempo_group(bpm):
    return "slow" if bpm < SLOW_BELOW else "fast" if bpm > FAST_ABOVE else "medium"


def shape(m):
    # Section order with repeats merged, e.g. "verse > montuno > ending"
    labels = []
    for s in m["sections"]:
        if not labels or labels[-1] != s["label"]:
            labels.append(s["label"])
    return " > ".join(labels)


def stops(m):
    # Full stops and rhythm breaks (event types are guesses unless Ayhan fixed them)
    return [e for e in m["events"] if e["kind"] in ("stop", "break")]


def bar_tempos(m):
    # (bar start, bpm) for every 8-count, from the map's beat times (measured)
    b = m["beats"][m["one_beat"]:]
    return [(b[i], 480 / (b[i + 8] - b[i])) for i in range(0, len(b) - 8, 8)]


def percentile(values, q):
    # Simple percentile (nearest rank), enough for a spread
    v = sorted(values)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


NAMES = {"brass": "the horns", "piano": "the piano", "piano2": "the piano", "bass": "the bass", "guitar": "the guitar",
         "vibes": "the vibes", "violin": "the violin", "flute": "the flute", "timbal": "the timbales", "congas": "the congas"}
NOT_A_LEAD = ("lead", "coro", "none", "other")   # singers are not standouts; "other" is a leftover stem, not an instrument


def who(name):
    # Plain name of a lead instrument for the Standouts text
    return NAMES.get(name, f"the {name}")


def candidates(m):
    # {kind: (time, what)}: one moment per kind this song could stand out with, from the first "1" on
    found = {}
    first_one = m["beats"][m["one_beat"]] - 0.05     # moments in the pickup before the first "1" are left out
    words = {"stop": "Full stop", "break": "Rhythm break", "bass_out": "The bass drops out"}
    for e in sorted(m["events"], key=lambda e: (-(e.get("strength") or 0), e["time"])):   # strongest first
        if e["kind"] in words and e["kind"] not in found and e["time"] >= first_one:
            found[e["kind"]] = (e["time"], words[e["kind"]])
    for s in merged_sections(m):   # D22: one block per run of the same label
        if s["start"] < first_one:
            continue
        lead = s["lead_instrument"]
        if s["label"] in ("mambo", "solo"):
            by = f", led by {who(lead)}" if lead not in NOT_A_LEAD else ""
            found.setdefault(f"section:{s['label']}", (s["start"], f"{s['label'].capitalize()}{by}"))
        elif lead not in NOT_A_LEAD:   # a mambo or solo already names its lead
            verb = "take" if who(lead).endswith("s") else "takes"
            found.setdefault(f"lead:{lead}", (s["start"], f"{who(lead).capitalize()} {verb} the lead"))
    # Wide BPM range is left out: on these recordings it came from beat-tracking wobble, not the band
    return found


def song_facts(m, maps):
    # {kind: (time, what)}: where this song is the extreme of all maps (needs 3 or more maps)
    found = {}
    if len(maps) < 3:
        return found
    first_one = m["beats"][m["one_beat"]]
    bpms = [x["bpm"] for x in maps]
    if m["bpm"] == max(bpms):
        found["fastest"] = (first_one, f"Fastest of the {len(maps)} songs ({m['bpm']:.0f} BPM)")
    elif m["bpm"] == min(bpms):
        found["slowest"] = (first_one, f"Slowest of the {len(maps)} songs ({m['bpm']:.0f} BPM)")
    mine, others = len(stops(m)), [len(stops(x)) for x in maps if x["id"] != m["id"]]
    if mine >= 2 and mine > max(others):
        t = min(e["time"] for e in stops(m))
        found["most stops"] = (t, f"Most breaks and stops: {mine} (the others have up to {max(others)})")
    return found


def standouts(m, have, n_songs, base_url, maps=()):
    # What makes this song different: where it is the extreme of all songs, then its rarest moments.
    # Rare = at most half of the songs have it; when fewer than MIN_STANDOUTS are rare, the next rarest fill up.
    picks = sorted((have[kind] / n_songs, t, kind, what) for kind, (t, what) in candidates(m).items())
    rare = [x for x in picks if x[0] <= RARE_SHARE]
    rare += [x for x in picks if RARE_SHARE < x[0] < 1][:max(0, MIN_STANDOUTS - len(rare))]   # never "all songs have this"
    rows = [(t, kind, what) for t, kind, what in ((t, k, w) for k, (t, w) in song_facts(m, maps).items())]
    for share, t, kind, what in rare:
        rarity = "only this song" if have[kind] == 1 else f"{have[kind]} of {n_songs} songs"
        rows.append((t, kind, f"{what} ({rarity})"))
    out = []
    for t, kind, what in rows[:MAX_STANDOUTS]:
        bar, count = bar_count(m, t)
        out.append({"time": round(t, 3), "clock": clock(t), "bar": bar, "count": count, "kind": kind,
                    "reason": what, "play": play_link(base_url, m["id"], lead_in(m, t))})
    return sorted(out, key=lambda s: s["time"])


def similar(m, maps, facts):
    # 2 or 3 closest songs: tempo gap, same shape and break count; each with a short reason
    me, ranked = facts[m["id"]], []
    for o in maps:
        if o["id"] == m["id"]:
            continue
        f = facts[o["id"]]
        gap = abs(m["bpm"] - o["bpm"])
        same = me["shape"] == f["shape"]
        score = gap + BREAK_WEIGHT * abs(me["breaks"] - f["breaks"]) - SHAPE_BONUS * same
        groups = f"both {me['tempo_group']}" if me["tempo_group"] == f["tempo_group"] else f"{me['tempo_group']} vs {f['tempo_group']}"
        reason = (f"{gap:.1f} bpm apart ({groups}), {'same shape' if same else 'other shape'}, "
                  f"{me['breaks']} vs {f['breaks']} breaks")
        ranked.append((round(score, 3), o["id"], {"id": o["id"], "title": o["title"], "reason": reason}))
    return [r for _, _, r in sorted(ranked, key=lambda x: (x[0], x[1]))[:SIMILAR]]


# ---------- Across songs ----------

def summary(values):
    v = [x for x in values if x is not None]
    if not v:
        return {"median": None, "min": None, "max": None, "songs": 0}
    return {"median": round(statistics.median(v), 3), "min": round(min(v), 3), "max": round(max(v), 3), "songs": len(v)}


def is_rough(n):
    return n is None or min(abs(n - 4), abs(n - 8)) > ROUGH_OFF


def patterns(maps, base_url):
    facts = {m["id"]: {"tempo_group": tempo_group(m["bpm"]), "shape": shape(m), "breaks": len(stops(m))} for m in maps}
    have = Counter(kind for m in maps for kind in candidates(m))   # how many songs have each kind of moment
    groups = {g: [m["id"] for m in maps if facts[m["id"]]["tempo_group"] == g] for g in ["slow", "medium", "fast"]}
    shapes = {}
    for m in maps:
        shapes.setdefault(facts[m["id"]]["shape"], []).append(m["id"])

    # Break habits: the count each stop or break lands on, and how many sit in the last bar before a new section
    positions, before_new = Counter(), 0
    for m in maps:
        starts = {s["start_bar"] for s in merged_sections(m)[1:]}   # D22: a new block, not a new part
        for e in stops(m):
            positions[e["count"]] += 1
            before_new += (e["bar"] + 1) in starts

    turns = [{"id": m["id"], "lead": m["usual_turns"].get("lead"), "coro": m["usual_turns"].get("coro")} for m in maps]
    for t in turns:
        t["rough"] = is_rough(t["lead"]) or is_rough(t["coro"])
    usual = {who: summary([t[who] for t in turns])["median"] for who in ["lead", "coro"]}

    songs = [{"id": m["id"], "title": m["title"], "bpm": m["bpm"], **facts[m["id"]],
              "similar": similar(m, maps, facts), "standouts": standouts(m, have, len(maps), base_url, maps)}
             for m in maps]
    return {
        "songs_with_map": [m["id"] for m in maps],
        "labels": ("bpm, times, beats and turn lengths are measured (from the maps); tempo groups, rare, rough and "
                   "similar use the guess thresholds below; section labels and event types are guesses from "
                   "EO-06/EO-07 unless Ayhan fixed them"),
        "thresholds": {"slow_below": SLOW_BELOW, "fast_above": FAST_ABOVE, "rough_off": ROUGH_OFF,
                       "shape_bonus": SHAPE_BONUS, "break_weight": BREAK_WEIGHT, "rare_share": RARE_SHARE,
                       "wide_bpm": WIDE_BPM},
        "tempo_groups": groups,
        "shapes": [{"shape": s, "songs": ids} for s, ids in sorted(shapes.items(), key=lambda x: (-len(x[1]), x[0]))],
        "timings": {"first_vocal": summary([m["first_vocal"] for m in maps]),
                    "first_mambo": summary([m["mambo_at"] for m in maps]),
                    "length": summary([m["duration"] for m in maps])},
        "breaks": {"positions": sorted(positions.items(), key=lambda x: (-x[1], x[0])), "total": sum(positions.values()),
                   "last_bar_before_new_section": before_new,
                   "per_song": [{"id": m["id"], "breaks": facts[m["id"]]["breaks"]} for m in maps]},
        "call_response": {"usual": usual, "per_song": turns},
        "songs": songs,
    }


# ---------- Readable file ----------

def turn_text(lead, coro):
    out = [f"{who} every {n} counts" + (" (rough)" if is_rough(n) else "") if n is not None else f"no {who} turns"
           for who, n in [("coro", coro), ("lead", lead)]]
    return ", ".join(out)


def patterns_md(p):
    names = {s["id"]: f"#{s['id']} {s['title']}" for s in p["songs"]}
    th = p["thresholds"]

    def when(x):
        return "none" if x["songs"] == 0 else (f"median {clock(x['median'])}, min {clock(x['min'])}, "
                                               f"max {clock(x['max'])} ({x['songs']} of {len(p['songs'])} songs)")

    lines = ["# El Oído patterns", "",
             f"{len(p['songs'])} songs with a map: " + ", ".join(names.values()) + ".",
             "With few songs the patterns only prove the code runs; they mean more after the full run.",
             f"Labels: {p['labels']}.", "",
             f"## Tempo groups (bpm measured; guess: slow under {th['slow_below']}, medium {th['slow_below']} to "
             f"{th['fast_above']}, fast above {th['fast_above']})"]
    bpm = {s["id"]: s["bpm"] for s in p["songs"]}
    for g, ids in p["tempo_groups"].items():
        lines.append(f"- {g}: " + (", ".join(f"{names[i]} ({bpm[i]} bpm)" for i in ids) or "none"))
    lines += ["", "## Song shapes (section order, repeats merged; section labels are guesses)"]
    lines += [f"- {s['shape']}: " + ", ".join(names[i] for i in s["songs"]) for s in p["shapes"]]
    t = p["timings"]
    lines += ["", "## Typical timings (measured; the mambo depends on the section labels)",
              f"- first vocal: {when(t['first_vocal'])}", f"- first mambo: {when(t['first_mambo'])}",
              f"- length: {when(t['length'])}"]
    b = p["breaks"]
    lines += ["", "## Break habits (stops and rhythm breaks; their types are guesses)",
              "- where they land: " + (" · ".join(f"on {c}: {n}" for c, n in b["positions"]) or "none"),
              f"- in the last bar before a new section: {b['last_bar_before_new_section']} of {b['total']}",
              "- per song: " + " · ".join(f"#{x['id']}: {x['breaks']}" for x in b["per_song"])]
    c = p["call_response"]
    lines += ["", f"## Call and response (usual turn length in counts, measured; rough = more than {th['rough_off']} "
                  "count away from 4 and 8)",
              f"- across songs (median): {turn_text(c['usual']['lead'], c['usual']['coro'])}"]
    lines += [f"- {names[x['id']]}: {turn_text(x['lead'], x['coro'])}" for x in c["per_song"]]
    lines += ["", "## Per song"]
    for s in p["songs"]:
        lines += ["", f"### {names[s['id']]} · {s['bpm']} bpm · {s['tempo_group']}", f"Shape: {s['shape']}", "",
                  "Similar songs:"]
        lines += [f"- {names.get(x['id'], '#' + str(x['id']))}: {x['reason']}" for x in s["similar"]] or ["- none"]
        lines += ["", "Standouts:"]
        lines += [f"- {x['clock']} bar {x['bar']} count {x['count']}: {x['reason']} · play: {x['play'] or '(no link)'}"
                  for x in s["standouts"]] or ["- none"]
    lines += ["", "## Choreo (Ayhan's rows from Airtable)"]
    lines += [f"- #{r['song']} bar {r['bar']} count {r['count'] or '1'} · {r['idea']} · {r['status'] or 'no status'}"
              f" · {r['move_idea'] or ''} · play: {r['play'] or '(no link)'}" for r in p["choreo"]] or ["- none yet"]
    return "\n".join(lines) + "\n"


# ---------- Airtable ----------

def read_all(at, table, fields=None):
    # Every record of a table (100 per page)
    records, offset = [], None
    while True:
        params = {"pageSize": 100}
        if fields:
            params["fields[]"] = fields
        if offset:
            params["offset"] = offset
        page = at.call("GET", table, params)
        records += page.get("records", [])
        offset = page.get("offset")
        if not offset:
            return records


def songs_fields(s):
    # The 4 Songs fields of one song (text only; the play links are in the files)
    return {"Tempo group": s["tempo_group"], "Shape": s["shape"],
            "Similar songs": "\n".join(f"#{x['id']} {x['title']}: {x['reason']}" for x in s["similar"]),
            "Standouts": "\n".join(f"{x['clock']} bar {x['bar']} count {x['count']}: {x['reason']}"
                                   for x in s["standouts"])}


def write_songs(at, song_recs, songs):
    # Upsert on ID with only the 4 fields, only rows whose values changed, 10 per call, typecast off
    by_id = {r["fields"].get("ID"): r for r in song_recs}
    rows = []
    for s in songs:
        rec = by_id.get(s["id"])
        if rec is None:
            print(f"   Airtable: song {s['id']} has no Songs row (song_map.py makes it); not written")
            continue
        new = songs_fields(s)
        if any(str(rec["fields"].get(k) or "").strip() != new[k].strip() for k in SONG_FIELDS):
            rows.append(dict(new, ID=s["id"]))
    at.upsert(SONGS_TABLE, "ID", rows)
    print(f"   Airtable: {len(rows)} Songs rows written, {len(songs) - len(rows)} unchanged")


def parse_count(text):
    # "1" to "8", "&" = half a count later; empty = 1. Returns (count, half) or None
    t = str(text or "1").strip()
    half = t.endswith("&")
    t = t.rstrip("&")
    t = t[:-2] if t.endswith(".0") else t   # 5.0 (a number field) counts as 5
    return (int(t), half) if t.isdigit() and 1 <= int(t) <= 8 else None


def choreo_time(m, bar, count_text):
    # (time, "") from the map's beats, or (None, why)
    c = parse_count(count_text)
    if c is None:
        return None, f"Count {count_text!r} is not 1 to 8 (with & or not)"
    if float(bar) != int(float(bar)):
        return None, f"Bar {bar} is not a whole number"
    i = m["one_beat"] + (int(float(bar)) - 1) * 8 + c[0] - 1
    if not 0 <= i < len(m["beats"]) - c[1]:
        return None, f"bar {bar} count {count_text or '1'} is outside the song"
    t = (m["beats"][i] + m["beats"][i + 1]) / 2 if c[1] else m["beats"][i]
    return round(t, 3), ""


def choreo(at, song_recs, choreo_recs, maps, base_url):
    # Ayhan's rows as they are; Play is filled only where it is empty and Song and Bar are set
    song_of = {r["id"]: r["fields"].get("ID") for r in song_recs}
    by_id = {m["id"]: m for m in maps}
    rows, fills = [], []
    for r in choreo_recs:
        f = r["fields"]
        link = f.get("Song") or []
        row = {"idea": f.get("Idea", ""), "song": song_of.get(link[0]) if link else None, "bar": f.get("Bar"),
               "count": f.get("Count", ""), "move_idea": f.get("Move idea", ""), "status": f.get("Status", ""),
               "play": f.get("Play", ""), "rec": r["id"]}   # rec: the Airtable record id (EO-14 edits by it)
        if not row["play"] and row["song"] is not None and row["bar"] is not None:
            m = by_id.get(row["song"])
            t, why = (None, f"song {row['song']} has no map") if m is None else choreo_time(m, row["bar"], row["count"])
            if t is not None and not base_url:
                why = "APP_BASE_URL is empty"
            if why:
                print(f"   Choreo '{row['idea']}': Play left empty ({why})")
            else:
                row["play"] = play_link(base_url, row["song"], lead_in(m, t))
                fills.append({"id": r["id"], "fields": {"Play": row["play"]}})
        rows.append(row)
    for i in range(0, len(fills), BATCH):   # update by record id: only the Play field
        at.call("PATCH", CHOREO_TABLE, body={"records": fills[i:i + BATCH], "typecast": False})
    print(f"   Airtable: Play filled on {len(fills)} of {len(rows)} Choreo rows (no other Choreo field is written)")
    return sorted_choreo(rows)


def sorted_choreo(rows):
    return sorted(rows, key=lambda r: (r["song"] is None, r["song"] or 0, r["bar"] is None, r["bar"] or 0,
                                       str(r["count"]), str(r["idea"]), str(r["move_idea"])))


# ---------- The run ----------

def run(results_dir=RESULTS, token=None, base=None, base_url=None, send=None):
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
    out_json, out_md = Path(results_dir) / "patterns.json", Path(results_dir) / "patterns.md"
    try:
        maps = load_maps(results_dir)
        if not maps:
            raise RuntimeError("no NN_map.json in data/results (run song_map.py first)")
        p = patterns(maps, base_url)
        # Choreo rows: from Airtable; without Airtable (or when it fails) keep the rows of the last patterns.json
        try:
            p["choreo"] = json.loads(out_json.read_text(encoding="utf-8")).get("choreo", [])
        except (OSError, ValueError):
            p["choreo"] = []
        if at:
            try:
                song_recs = read_all(at, SONGS_TABLE, ["ID"] + SONG_FIELDS)
                choreo_recs = read_all(at, CHOREO_TABLE)
                p["choreo"] = choreo(at, song_recs, choreo_recs, maps, base_url)
                write_songs(at, song_recs, p["songs"])
            except RuntimeError as e:   # make_send's messages never hold the token
                print(f"Airtable: ERROR {e}; the files are still built")
        out_json.write_text(json.dumps(p, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        out_md.write_text(patterns_md(p), encoding="utf-8")
        print(f"DONE patterns: {len(maps)} songs ({', '.join(f'#{i}' for i in p['songs_with_map'])}), "
              f"{len(p['choreo'])} Choreo rows; {out_json.name}, {out_md.name}")
    finally:
        if at:
            print(f"Airtable: {at.calls} API calls this run (Free plan: 1,000 per month)")


def main():
    argparse.ArgumentParser(description="EO-10 patterns across every song map (no options)").parse_args()
    load_dotenv(ROOT / ".env")
    try:
        run()
    except Exception as e:
        print(f"ERROR patterns: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
