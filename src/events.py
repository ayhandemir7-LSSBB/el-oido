"""EO-06 breaks and hits: stops, rhythm breaks, bass out, big hits and rolls of one song, placed on the count.

How each event is found (all thresholds in the block below; "guess" = a starting value to tune):
  - stop: the full mix stays STOP_DB under the song's loud level for at least STOP_MIN_BEATS beats.
  - break: the percussion lanes (PERC_LANES) drop BREAK_DROP_DB under their own median per-beat level
    for at least BREAK_MIN_BEATS beats while the melodic lanes keep playing (above MELODIC_ON_DB).
  - bass_out: the bass lane is under BASS_SILENT_DB of the loud level for at least BASS_OUT_MIN_BEATS beats.
  - hit: onsets in at least HIT_MIN_LANES lanes within HIT_WINDOW_MS, AND the mix jumps at least
    HIT_JUMP_DB over its local median accent (the beats around it); when brass is one of the lanes,
    HIT_BRASS_JUMP_DB is enough. This keeps the normal groove (congas, maracas, bass on every beat) out.
    Hits closer than HIT_MIN_GAP_BEATS keep only the strongest.
  - roll: timbal or congas with at least ROLL_HITS_PER_BEAT onsets per beat for ROLL_MIN_BEATS beats or more;
    land_count = the count of the first beat after the roll.
  Level events (stop, break, bass_out) must start and end inside the song (music before and after),
  so the intro and the ending are not tagged.
Place in the count: place() snaps the time to the nearest beat or "&" (midpoint between two beats).
  bar = (beat index - one_beat) // 8 + 1, so beats before the first "1" give bar 0 or a negative bar (kept as is).
Strength 0..1 (guess) = half the share of lanes involved + half the loudness change, rounded to 2.
Ayhan's review in data/events_review.csv always wins (rows match by type and time, not event_id): "wrong" moves
the nearest event of that type within one beat of the row's time to "rejected"; "missed" adds one with source "ayhan".
Hits count a cloud lane "X2" and the local lane "X" as one lane.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
import beats as bt
import layers
from split_local import find_audio

REVIEWS_CSV = ROOT / "data" / "events_review.csv"   # Ayhan's verdicts (read only here)
RESULTS = ROOT / "data" / "results"

# ---------- THRESHOLDS (one line each; the tuning cell patches these lines) ----------
STOP_DB = -25               # guess: stop = full mix this many dB under the song's loud level
STOP_MIN_BEATS = 0.5        # guess: shortest stop, in beats
BREAK_DROP_DB = -15         # guess: break = percussion this many dB under its own median per-beat level
BREAK_MIN_BEATS = 2         # guess: shortest break, in beats
MELODIC_ON_DB = -30         # guess: melodic lanes play above the loud level plus this (start = layers.ACTIVE_DB)
BASS_SILENT_DB = -30        # guess: bass is out under the loud level plus this (start = layers.ACTIVE_DB)
BASS_OUT_MIN_BEATS = 4      # guess: shortest bass out, in beats
ONSET_DELTA = 0.1           # guess: librosa onset_detect delta per lane (higher = fewer onsets)
HIT_WINDOW_MS = 60          # guess: onsets of different lanes this close (ms) are "together"
HIT_MIN_LANES = 3           # guess: a hit needs onsets in at least this many lanes
HIT_JUMP_DB = 3             # guess: and the mix this many dB over its local median accent
HIT_BRASS_JUMP_DB = 1.5     # guess: the jump needed when brass is one of the lanes
HIT_LOCAL_BEATS = 8         # guess: the local median accent uses this many beats before and after
HIT_MIN_GAP_BEATS = 1       # guess: hits closer than this (beats) keep only the strongest
BIG_HIT_LANES = 6           # guess: this many lanes together = full lane share of a hit's strength
HIT_FULL_DB = 10            # guess: a jump this big (dB) = full loudness part of a hit's strength
LEVEL_FULL_DB = 30          # guess: a drop this big (dB) = full loudness part of a stop/break/bass_out strength
ROLL_HITS_PER_BEAT = 3      # guess: onsets per beat for a roll (16ths at salsa tempo give about 3 to 4)
ROLL_MIN_BEATS = 1          # guess: shortest roll, in beats
THRESHOLD_NAMES = ["STOP_DB", "STOP_MIN_BEATS", "BREAK_DROP_DB", "BREAK_MIN_BEATS", "MELODIC_ON_DB",
                   "BASS_SILENT_DB", "BASS_OUT_MIN_BEATS", "ONSET_DELTA", "HIT_WINDOW_MS", "HIT_MIN_LANES",
                   "HIT_JUMP_DB", "HIT_BRASS_JUMP_DB", "HIT_LOCAL_BEATS", "HIT_MIN_GAP_BEATS", "BIG_HIT_LANES",
                   "HIT_FULL_DB", "LEVEL_FULL_DB", "ROLL_HITS_PER_BEAT", "ROLL_MIN_BEATS"]

PERC_LANES = ["congas", "timbal", "maracas", "bells", "drums", "percussion"]   # every other kept lane is melodic
ROLL_LANES = ["timbal", "congas"]
TYPES = ["stop", "break", "bass_out", "hit", "roll"]
LABELS = {"stop": "Full stop", "break": "Rhythm break", "bass_out": "Bass out", "hit": "Big hit", "roll": "Roll"}
SR, HOP = layers.SR, layers.HOP


# ---------- Small helpers (no audio needed) ----------

def db(x):
    # Level -> dB (tiny floor so silence does not give -inf)
    return 20 * np.log10(np.maximum(x, 1e-9))


def place(beats, counts, one_beat, t):
    # (bar, count) of time t: nearest of beat i, its "&" (midpoint) and beat i+1, where beat i is at or before t
    beats = np.asarray(beats, dtype=float)
    i = max(0, int(np.searchsorted(beats, t, side="right")) - 1)
    if i + 1 < len(beats):
        spots = [beats[i], (beats[i] + beats[i + 1]) / 2, beats[i + 1]]
        k = int(np.argmin([abs(t - s) for s in spots]))
    else:
        k = 0
    j = i + 1 if k == 2 else i
    count = str(counts[j]) + ("&" if k == 1 else "")
    return (j - one_beat) // 8 + 1, count


def runs(mask, min_len):
    # (start, end) of True runs at least min_len long, end exclusive; runs touching either edge are left out
    out, start = [], None
    mask = list(mask)
    for i, m in enumerate(mask + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            if i - start >= min_len and start > 0 and i < len(mask):
                out.append((start, i))
            start = None
    return out


def strength(share, change_db, full_db):
    # Half lane share, half loudness change (both 0..1), rounded to 2
    return round(0.5 * min(1.0, share) + 0.5 * float(np.clip(change_db / full_db, 0, 1)), 2)


def make_event(grid, kind, t, end, power, lanes, detail, **extra):
    # One event dict; grid = (beats, counts, one_beat)
    t = round(float(t), 3)
    bar, count = place(*grid, t)
    ev = {"id": "", "time": t, "end": None if end is None else round(float(end), 3), "bar": int(bar),
          "count": count, "type": kind, "strength": power, "lanes": list(lanes), "source": "guess",
          "label": LABELS[kind], "detail": detail}
    ev.update(extra)
    return ev


def join(names):
    return ", ".join(names) if names else "none"


# ---------- Finders (inputs: per-beat levels, frame RMS, onset times) ----------

def find_stops(grid, mix_rms, lane_rms, loud):
    # Mix under loud + STOP_DB for at least STOP_MIN_BEATS beats, inside the beat grid
    beats = np.asarray(grid[0])
    beat_len = float(np.median(np.diff(beats)))
    f0, f1 = [int(round(b * SR / HOP)) for b in (beats[0], beats[-1])]
    quiet = db(mix_rms[f0:f1]) < db(loud) + STOP_DB
    events = []
    for a, b in runs(quiet, STOP_MIN_BEATS * beat_len * SR / HOP):
        fa, fb = f0 + a, f0 + b
        silent = [k for k, r in lane_rms.items() if db(r[fa:fb].mean()) < db(loud) + STOP_DB]
        depth = db(loud) - db(mix_rms[fa:fb].mean())
        n_beats = (fb - fa) * HOP / SR / beat_len
        events.append(make_event(grid, "stop", fa * HOP / SR, fb * HOP / SR,
                                 strength(len(silent) / max(1, len(lane_rms)), depth, LEVEL_FULL_DB),
                                 silent, f"everything quiet for {n_beats:.1f} beats"))
    return events


def group_level(levels, names):
    # Combined level of several lanes (energy sum)
    return np.sqrt(sum(levels[k] ** 2 for k in names)) if names else None


def find_breaks(grid, beat_levels, loud):
    # Percussion BREAK_DROP_DB under its median while the melodic lanes play, for BREAK_MIN_BEATS beats
    beats = grid[0]
    perc = [k for k in beat_levels if k in PERC_LANES]
    melodic = [k for k in beat_levels if k not in PERC_LANES]
    if not perc or not melodic:
        return []
    p, m = db(group_level(beat_levels, perc)), db(group_level(beat_levels, melodic))
    mask = (p < np.median(p) + BREAK_DROP_DB) & (m > db(loud) + MELODIC_ON_DB)
    events = []
    for a, b in runs(mask, BREAK_MIN_BEATS):
        out = [k for k in perc if db(beat_levels[k][a:b].mean()) < np.median(db(beat_levels[k])) + BREAK_DROP_DB]
        out = out or perc
        play = [k for k in melodic if db(beat_levels[k][a:b].mean()) > db(loud) + MELODIC_ON_DB]
        drop = float(np.median(p) - p[a:b].mean())
        events.append(make_event(grid, "break", beats[a], beats[b], strength(len(out) / len(perc), drop, LEVEL_FULL_DB),
                                 out, f"{join(out)} out; {join(play)} play"))
    return events


def find_bass_out(grid, beat_levels, loud):
    # Bass under loud + BASS_SILENT_DB for BASS_OUT_MIN_BEATS beats (bass plays before and after)
    if "bass" not in beat_levels:
        return []
    beats, level = grid[0], db(beat_levels["bass"])
    events = []
    for a, b in runs(level < db(loud) + BASS_SILENT_DB, BASS_OUT_MIN_BEATS):
        drop = float(np.median(level) - level[a:b].mean())
        events.append(make_event(grid, "bass_out", beats[a], beats[b], strength(1.0, drop, LEVEL_FULL_DB),
                                 ["bass"], f"bass out for {b - a} beats"))
    return events


def accent(mix_rms, t):
    # Loudest mix frame in the 100 ms from time t
    f = int(round(t * SR / HOP))
    return float(mix_rms[f:f + 5].max()) if f < len(mix_rms) else 0.0


def base_lane(lane, lanes):
    # A cloud lane "X2" is the same instrument as the local lane "X" (piano2 -> piano)
    return lane[:-1] if lane.endswith("2") and lane[:-1] in lanes else lane


def find_hits(grid, onsets, mix_rms):
    # onsets: {lane: [times]}. Groups of onsets within HIT_WINDOW_MS, then the lane and loudness rules
    beats = np.asarray(grid[0])
    beat_len = float(np.median(np.diff(beats)))
    beat_acc = np.array([accent(mix_rms, b) for b in beats])
    allon = sorted((t, k) for k, ts in onsets.items() for t in ts)
    found, i = [], 0
    while i < len(allon):
        j = i
        while j < len(allon) and allon[j][0] - allon[i][0] <= HIT_WINDOW_MS / 1000:
            j += 1
        group = allon[i:j]
        i = j
        lanes = sorted({k for _, k in group})
        voices = {base_lane(k, onsets) for k in lanes}   # piano + piano2 count as one lane
        if len(voices) < HIT_MIN_LANES:
            continue
        t = float(np.median([x for x, _ in group]))
        near = int(np.argmin(np.abs(beats - t)))
        ref = np.median(beat_acc[max(0, near - HIT_LOCAL_BEATS):near + HIT_LOCAL_BEATS + 1])
        jump = float(db(accent(mix_rms, t)) - db(ref))
        if jump < (HIT_BRASS_JUMP_DB if "brass" in voices else HIT_JUMP_DB):
            continue
        found.append(make_event(grid, "hit", t, None,
                                strength(len(voices) / BIG_HIT_LANES, jump, HIT_FULL_DB),
                                lanes, f"{join(lanes)} together ({jump:+.1f} dB)"))
    # Hits closer than HIT_MIN_GAP_BEATS: keep the strongest
    kept = []
    for ev in sorted(found, key=lambda e: -e["strength"]):
        if all(abs(ev["time"] - k["time"]) >= HIT_MIN_GAP_BEATS * beat_len for k in kept):
            kept.append(ev)
    return sorted(kept, key=lambda e: e["time"])


def find_rolls(grid, onsets):
    # Timbal or congas with ROLL_HITS_PER_BEAT onsets per beat for ROLL_MIN_BEATS beats or more
    beats, counts = np.asarray(grid[0]), grid[1]
    lanes = [k for k in ROLL_LANES if k in onsets]
    if not lanes:
        return []
    per_beat = {k: np.histogram(onsets[k], bins=beats)[0] for k in lanes}   # onsets from each beat to the next
    dense = {k: v >= ROLL_HITS_PER_BEAT for k, v in per_beat.items()}
    mask = np.any([dense[k] for k in lanes], axis=0)
    events = []
    for a, b in runs(mask, ROLL_MIN_BEATS):
        who = [k for k in lanes if dense[k][a:b].any()]
        density = max(per_beat[k][a:b].mean() for k in who)
        land = counts[b]   # the first beat after the roll
        # strength: share of roll lanes rolling + density (just at the threshold = 1/4, 3 more onsets per beat = full)
        events.append(make_event(grid, "roll", beats[a], beats[b],
                                 strength(len(who) / len(lanes), density - ROLL_HITS_PER_BEAT + 1, 4),
                                 who, f"{join(who)} roll, lands on {land}", land_count=int(land)))
    return events


# ---------- Ayhan's review (no audio needed) ----------

def read_reviews(song_id, reviews_csv=REVIEWS_CSV):
    # This song's rows of events_review.csv (song_id, event_id, time, type, verdict, note)
    if not Path(reviews_csv).exists():
        return []
    with open(reviews_csv, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if (r.get("song_id") or "").strip() == str(song_id)]


def apply_review(events, rows, beat_len, grid):
    # Returns (events, rejected). Rows match by type and time only (event_id is not used).
    # "wrong": the nearest event of that type within one beat -> rejected. "missed": add (source ayhan).
    events, rejected, added = list(events), [], []
    for r in rows:
        verdict, kind = (r.get("verdict") or "").strip().lower(), (r.get("type") or "").strip()
        try:
            t = float(r.get("time") or "")
        except ValueError:
            continue
        if verdict == "wrong":
            near = [e for e in events if e["type"] == kind and abs(e["time"] - t) <= beat_len]
            if near:
                worst = min(near, key=lambda e: abs(e["time"] - t))
                rejected.append(worst)
                events.remove(worst)
        elif verdict == "missed" and kind in LABELS:
            ev = make_event(grid, kind, t, None, 1.0, [], f"added by Ayhan{': ' + r['note'] if r.get('note') else ''}")
            ev["source"] = "ayhan"
            ev["id"] = f"m{len(added) + 1:03d}"
            if kind == "roll":
                ev["land_count"] = None   # unknown for an added roll
            added.append(ev)
    return sorted(events + added, key=lambda e: e["time"]), rejected


# ---------- One song ----------

def result_path(song_id, results_dir=RESULTS):
    return Path(results_dir) / f"{song_id:02d}_events.json"


def run(song_id, force=False, reviews_csv=REVIEWS_CSV, results_dir=RESULTS):
    # Inputs (beats, layers) always come from data/results/; results_dir is only where the events file goes
    import librosa
    out = result_path(song_id, results_dir)
    if out.exists() and not force:
        print(f"SKIP song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out} exists")
        return
    if not bt.result_path(song_id).exists():
        raise RuntimeError(f"no beats file for song {song_id} (run EO-05 beats.py first)")
    b = json.loads(bt.result_path(song_id).read_text(encoding="utf-8"))
    grid = (b["beats"], b["counts"], b["one_beat"])
    beats = np.asarray(b["beats"])
    beat_len = float(np.median(np.diff(beats)))
    frames = librosa.time_to_frames(beats, sr=SR, hop_length=HOP)
    lanes = layers.load(song_id)["lanes"]

    # 1. Measure: mix and lane levels, lane onsets (lane audio = sum of its files)
    mix_rms = layers.frame_rms(layers.load_mono(find_audio(song_id)))
    loud = layers.loud_level(mix_rms)
    lane_rms, onsets = {}, {}
    for lane, files in lanes.items():
        ys = [layers.load_mono(ROOT / f) for f in files]
        n = min(len(v) for v in ys)
        y = sum(v[:n] for v in ys)
        lane_rms[lane] = layers.frame_rms(y)
        onsets[lane] = librosa.onset.onset_detect(y=y, sr=SR, hop_length=HOP, delta=ONSET_DELTA, units="time")
    beat_levels = {k: bt.per_beat_level(r, frames) for k, r in lane_rms.items()}

    # 2. Find, number in time order, then Ayhan's review wins
    found = (find_stops(grid, mix_rms, lane_rms, loud) + find_breaks(grid, beat_levels, loud)
             + find_bass_out(grid, beat_levels, loud) + find_hits(grid, onsets, mix_rms) + find_rolls(grid, onsets))
    found.sort(key=lambda e: (e["time"], e["type"]))
    for i, ev in enumerate(found):
        ev["id"] = f"e{i + 1:03d}"
    events, rejected = apply_review(found, read_reviews(song_id, reviews_csv), beat_len, grid)

    counts = {k: sum(e["type"] == k for e in events) for k in TYPES}
    result = {
        "id": song_id, "events": events, "rejected": rejected,
        "thresholds": {k: globals()[k] for k in THRESHOLD_NAMES},
        "counts_per_type": counts,
        "labels": "times measured from audio; strength and types are guesses until reviewed",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")

    # 3. Report
    print(f"   lanes: {list(lanes)} (percussion: {[k for k in lanes if k in PERC_LANES]})")
    print(f"   events per type (guess): {counts}; rejected by review: {len(rejected)}")
    print(f"DONE song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")


def main():
    parser = argparse.ArgumentParser(description="EO-06 breaks and hits for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="redo the events file")
    args = parser.parse_args()
    try:
        run(args.id, args.force)
    except SystemExit:
        raise
    except Exception as e:
        print(f"ERROR song {args.id}: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
