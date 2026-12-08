"""EO-07 sections and who leads: a section map of one song, singer entries, call and response, lead instrument.

How it works (all thresholds in the block below; "guess" = a starting value to tune with Ayhan's review):
  1. Per bar (8 counts from each "1"), every kept lane gets a level in dB against the song's loud level,
     clipped to FLOOR_DB. A bar is then a vector: which lanes play and how loud.
  2. Boundaries (novelty): at each bar, the distance (RMS over lanes, in dB) between the mean vector of the
     NOVELTY_BARS bars before and the NOVELTY_BARS bars after. Peaks (highest within PEAK_BARS bars each side)
     of at least NOVELTY_DB become boundaries, on the "1" of that bar. The first vocal bar is always a boundary.
  3. A stop, break or roll from EO-06 (PULL_TYPES; rolls only when they land on a "1", ROLL_ON_1_ONLY) within
     PULL_BARS bar of a boundary pulls it to the first "1" at or after the end of that event (the nearest event counts).
  4. Sections shorter than MIN_BARS merge into a neighbour (the weaker boundary goes).
  5. Labels by the rule table in label_for(); lead instrument = loudest non-rhythm lane (lead_instrument()).
Bars: bar 1 starts at the first "1" (the same numbers as EO-06). The beats before it belong to the first
section, which starts at 0.0 s; the last section ends at the song's end. end_bar is the last bar (inclusive).
Ayhan's review in data/sections_review.csv wins (read only here): once a song has any row with verdict ok or fix,
his rows are the section list on every re-run: ok keeps the row's start_bar and label, fix uses fix_label and/or
fix_start_bar, rows with no verdict count as ok. Times, lead instrument, singer entries and turns are measured again.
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
import events as ev
import layers
from split_local import find_audio

REVIEW_CSV = ROOT / "data" / "sections_review.csv"   # Ayhan's verdicts (read only here)
RESULTS = ROOT / "data" / "results"

# ---------- THRESHOLDS (one line each) ----------
FLOOR_DB = -40              # guess: lane levels under the loud level minus 40 dB count as silence in the bar vector
PLAY_DB = -30               # guess: a lane plays (in a bar or beat) above the loud level plus this (= layers.ACTIVE_DB)
NOVELTY_BARS = 4            # guess: bars compared before and after each bar
PEAK_BARS = 2               # guess: a boundary is the highest novelty within this many bars each side
NOVELTY_DB = 5              # guess: and at least this big (RMS over lanes, dB); 2x this = full boundary confidence
PULL_BARS = 1               # guess: a stop, break or roll this close (bars) to a boundary pulls it
PULL_TYPES = ["stop", "break", "roll"]   # from the card
ROLL_ON_1_ONLY = True       # guess: only rolls that land on a "1" pull (the pilots have about 1 roll per bar, measured)
MIN_BARS = 4                # guess: shorter sections merge into a neighbour
VOCAL_SHARE = 0.25          # guess: a singer is in a section when it plays in this share of its bars
BRASS_SHARE = 0.5           # guess: mambo needs brass playing in this share of the bars
BRASS_DB = -20              # guess: and brass "strong": its energy (energy_db) above the loud level plus this
ON_TOP_DB = 6               # guess: solo = the top instrument this many dB over the next one
ENTRY_QUIET_BARS = 2        # from the card: a singer entry needs this many silent bars before it
TURN_GAP_BEATS = 4          # guess: silent beats up to this many inside one singer's turn still belong to it
MIN_TURN_BEATS = 2          # guess: shorter singing runs are not turns
MIN_TURNS = 2               # guess: montuno needs at least this many lead turns AND coro turns
LOW_CONFIDENCE = 0.5        # guess: under this, the section gets a reason
THRESHOLD_NAMES = ["FLOOR_DB", "PLAY_DB", "NOVELTY_BARS", "PEAK_BARS", "NOVELTY_DB", "PULL_BARS", "PULL_TYPES",
                   "ROLL_ON_1_ONLY", "MIN_BARS", "VOCAL_SHARE", "BRASS_SHARE", "BRASS_DB", "ON_TOP_DB", "ENTRY_QUIET_BARS",
                   "TURN_GAP_BEATS", "MIN_TURN_BEATS", "MIN_TURNS", "LOW_CONFIDENCE"]

LABELS = ["intro", "verse", "montuno", "mambo", "solo", "ending"]   # the fixed list
VOCALS = ["lead", "coro"]
RHYTHM = ["bass", "congas", "timbal", "maracas", "drums", "percussion", "bells"]   # never lead instrument (bass: only when alone)
REVIEW_COLS = ["song_id", "start_bar", "end_bar", "label", "verdict", "fix_label", "fix_start_bar", "note"]
SR, HOP = layers.SR, layers.HOP


# ---------- Boundaries (input: bar vectors, no audio needed) ----------

def novelty(X):
    # X: bars x lanes (dB). Distance between the mean of NOVELTY_BARS bars before and after each bar
    n = len(X)
    nov = np.zeros(n)
    for i in range(1, n):
        a, b = X[max(0, i - NOVELTY_BARS):i].mean(axis=0), X[i:i + NOVELTY_BARS].mean(axis=0)
        nov[i] = float(np.sqrt(np.mean((a - b) ** 2)))
    return nov


def peaks(nov):
    # {bar index: strength} for novelty peaks of at least NOVELTY_DB, at least MIN_BARS from either end
    n = len(nov)
    return {i: float(nov[i]) for i in range(MIN_BARS, n - MIN_BARS + 1)
            if nov[i] >= NOVELTY_DB and nov[i] == nov[max(0, i - PEAK_BARS):i + PEAK_BARS + 1].max()}


def pull(bounds, bar_times, beat_len, song_events):
    # A stop/break/roll within PULL_BARS bars of a boundary moves it to the first "1" at or after the event's end
    bar_len = 8 * beat_len
    pulls = [e for e in song_events if e["type"] in PULL_TYPES
             and not (e["type"] == "roll" and ROLL_ON_1_ONLY and e.get("land_count") != 1)]
    out = {}
    for k, s in bounds.items():
        near = [e for e in pulls if abs(e["time"] - bar_times[k]) <= PULL_BARS * bar_len]
        if near:
            e = min(near, key=lambda e: abs(e["time"] - bar_times[k]))
            end = e["end"] if e["end"] is not None else e["time"]
            later = [j for j in range(len(bar_times) - 1) if bar_times[j] >= end - beat_len / 2]
            k = later[0] if later else k
        if 0 < k < len(bar_times) - 1:
            out[k] = max(s, out.get(k, 0))
    return out


def merge_short(bounds, n_bars):
    # Remove boundaries until every section has at least MIN_BARS bars (first/last: their only boundary goes)
    bounds = dict(bounds)
    while bounds:
        ks = sorted(bounds)
        edges = [0] + ks + [n_bars]
        lengths = [b - a for a, b in zip(edges[:-1], edges[1:])]
        i = int(np.argmin(lengths))
        if lengths[i] >= MIN_BARS:
            break
        if i == 0:
            drop = ks[0]
        elif i == len(ks):
            drop = ks[-1]
        else:
            drop = min(ks[i - 1], ks[i], key=lambda k: bounds[k])   # the weaker of its two boundaries
        del bounds[drop]
    return bounds


# ---------- Singers (input: per-beat levels in dB against the loud level) ----------

def singer_entries(beat_db, grid):
    # Lead or coro starting after ENTRY_QUIET_BARS silent bars: who, time, bar, count
    quiet = 8 * ENTRY_QUIET_BARS
    out = []
    for who in VOCALS:
        if who not in beat_db:
            continue
        on = beat_db[who] > PLAY_DB
        for i in range(len(on)):   # the song start counts as silence
            if on[i] and not on[max(0, i - quiet):i].any():
                bar, count = ev.place(*grid, grid[0][i])
                out.append({"who": who, "time": round(float(grid[0][i]), 3), "bar": int(bar), "count": count})
    return sorted(out, key=lambda e: e["time"])


def who_sings(beat_db):
    # Per beat: "lead", "coro" (the louder one when both sing) or None
    lead = beat_db.get("lead", np.full(len(next(iter(beat_db.values()))), -99.0))
    coro = beat_db.get("coro", np.full(len(lead), -99.0))
    return ["lead" if l > PLAY_DB and l >= c else "coro" if c > PLAY_DB else None for l, c in zip(lead, coro)]


def turns(who, lo, hi):
    # Turns in beats lo..hi-1: runs of one singer (gaps up to TURN_GAP_BEATS bridged), at least MIN_TURN_BEATS long
    runs = []
    for i in range(lo, hi):
        if who[i] is None:
            continue
        if runs and runs[-1]["who"] == who[i] and i - runs[-1]["last"] <= TURN_GAP_BEATS + 1:
            runs[-1]["last"] = i
        else:
            runs.append({"who": who[i], "first": i, "last": i})
    runs = [r for r in runs if r["last"] - r["first"] + 1 >= MIN_TURN_BEATS]
    joined = []   # dropping short runs can leave two turns of the same singer side by side: join them
    for r in runs:
        if joined and joined[-1]["who"] == r["who"] and r["first"] - joined[-1]["last"] <= TURN_GAP_BEATS + 1:
            joined[-1]["last"] = r["last"]
        else:
            joined.append(dict(r))
    for r, nxt in zip(joined, joined[1:] + [None]):
        # length in counts: up to the next turn when it follows within TURN_GAP_BEATS, else its own beats
        close = nxt is not None and nxt["first"] - r["last"] - 1 <= TURN_GAP_BEATS
        r["counts"] = (nxt["first"] if close else r["last"] + 1) - r["first"]
    return joined


def usual(turn_list):
    # Median turn length per singer, rounded to whole counts (None when the singer has no turn)
    out = {}
    for who in VOCALS:
        lengths = [t["counts"] for t in turn_list if t["who"] == who]
        out[who] = int(round(float(np.median(lengths)))) if lengths else None
    text = ", ".join(f"{w} every {n} counts" for w, n in out.items() if n) or "no turns"
    return out, text + " (median turn length)"


# ---------- Labels and lead instrument (input: per-bar levels of one section) ----------

def energy_db(d):
    # Mean energy of per-bar dB levels, back in dB (a singer who sings half the bars still counts strongly)
    return float(10 * np.log10(np.mean(10 ** (np.asarray(d) / 10))))


def lead_instrument(sec_db):
    # Non-rhythm lane with the most energy (piano and piano2 count once as piano); bass only when nothing else plays
    level = {}
    for lane, d in sec_db.items():
        name = "piano" if lane == "piano2" else lane
        if lane not in RHYTHM:
            level[name] = max(level.get(name, -99.0), energy_db(d))
    if level and max(level.values()) > PLAY_DB:
        return max(level, key=level.get)
    if "bass" in sec_db and energy_db(sec_db["bass"]) > PLAY_DB:
        return "bass"
    return "none"


def label_for(sec_db, is_last, is_intro, n_lead_turns, n_coro_turns):
    # The rule table. sec_db: {lane: per-bar dB of this section}. Returns (label, label confidence 0..1, reason)
    share = {k: float(np.mean(d > PLAY_DB)) for k, d in sec_db.items()}
    lead, coro = share.get("lead", 0.0) >= VOCAL_SHARE, share.get("coro", 0.0) >= VOCAL_SHARE
    top = {}   # piano and piano2 count once as piano
    for k, d in sec_db.items():
        if k not in RHYTHM + VOCALS:
            name = "piano" if k == "piano2" else k
            top[name] = max(top.get(name, -99.0), energy_db(d))
    others = sorted(top.values(), reverse=True)
    margin = others[0] - (others[1] if len(others) > 1 else FLOOR_DB) if others else 0.0
    brass = "brass" in sec_db and share["brass"] >= BRASS_SHARE and energy_db(sec_db["brass"]) > BRASS_DB
    # | label   | rule                                                        | label confidence        |
    # | ending  | the last section                                            | 1 (by position)         |
    # | intro   | everything before the first vocal                           | share of bars w/o voice |
    # | montuno | lead AND coro, each with MIN_TURNS turns (they alternate)   | turns / (2 x MIN_TURNS) |
    # | verse   | lead sings, coro silent                                     | lead share x no coro    |
    # | mambo   | no vocals, brass strong (needs brass)                       | brass share             |
    # | solo    | no vocals, no strong brass, one instrument ON_TOP_DB on top | margin / (2 x ON_TOP_DB)|
    if is_last:
        return "ending", 1.0, ""
    if is_intro:
        return "intro", 1.0 - max(share.get("lead", 0.0), share.get("coro", 0.0)), "voices in the intro"
    if lead and coro and min(n_lead_turns, n_coro_turns) >= MIN_TURNS:
        return "montuno", min(1.0, min(n_lead_turns, n_coro_turns) / (2 * MIN_TURNS)), "few lead/coro turns"
    if lead and not coro:
        return "verse", min(1.0, share["lead"] / (2 * VOCAL_SHARE)) * (1 - share.get("coro", 0.0)), "lead sings little"
    if lead or coro:   # voices, but no rule fits: closest label, low confidence
        return ("montuno" if coro else "verse"), 0.3, "lead and coro sing but do not take clear turns"
    if brass:
        return "mambo", share["brass"], "brass plays in few bars"
    if margin >= ON_TOP_DB:
        return "solo", min(1.0, margin / (2 * ON_TOP_DB)), "the top instrument is only a little louder"
    return "solo", 0.3, f"no vocals, no strong brass, no instrument clearly on top ({margin:.1f} dB, measured)"


# ---------- Ayhan's review (no audio needed) ----------

def read_review(song_id, review_csv=REVIEW_CSV):
    # [(start_bar, label)] from Ayhan's rows, or None when the song has no ok/fix verdict yet
    if not Path(review_csv).exists():
        return None
    with open(review_csv, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("song_id") or "").strip() == str(song_id)]
    if not any((r.get("verdict") or "").strip().lower() in ("ok", "fix") for r in rows):
        return None
    starts = {}
    for r in rows:   # a "fix" row wins over an "ok" row with the same start bar
        fix = (r.get("verdict") or "").strip().lower() == "fix"
        try:
            start = int(float((r.get("fix_start_bar") or "").strip() or r["start_bar"]) if fix else float(r["start_bar"]))
        except ValueError:
            raise RuntimeError(f"sections_review.csv song {song_id}: start bar not a number in row {dict(r)}")
        label = ((r.get("fix_label") or "").strip() or r["label"].strip()) if fix else r["label"].strip()
        if label not in LABELS:
            raise RuntimeError(f"sections_review.csv song {song_id} bar {start}: label '{label}' is not one of {LABELS}")
        # a moved start onto another section (a join) keeps that section's label unless fix_label is set
        if start not in starts or (fix and (r.get("fix_label") or "").strip()):
            starts[start] = label
    return sorted(starts.items())


# ---------- One song ----------

def result_path(song_id, results_dir=RESULTS):
    return Path(results_dir) / f"{song_id:02d}_sections.json"


def lane_rms(files):
    # Frame RMS of one lane (the sum of its files, e.g. bass + guitar when merged)
    ys = [layers.load_mono(ROOT / f) for f in files]
    n = min(len(v) for v in ys)
    return layers.frame_rms(sum(v[:n] for v in ys))


def run(song_id, force=False, review_csv=REVIEW_CSV, results_dir=RESULTS):
    # Inputs (beats, layers, events) always come from data/results/; results_dir is only where the sections file goes
    import librosa
    out = result_path(song_id, results_dir)
    if out.exists() and not force:
        print(f"SKIP song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out} exists")
        return
    for name, path in [("beats (EO-05)", bt.result_path(song_id)), ("layers (EO-05)", layers.result_path(song_id)),
                       ("events (EO-06)", ev.result_path(song_id))]:
        if not path.exists():
            raise RuntimeError(f"no {name} file for song {song_id}: {path.name}")
    b = json.loads(bt.result_path(song_id).read_text(encoding="utf-8"))
    grid = (b["beats"], b["counts"], b["one_beat"])
    beats, one = np.asarray(b["beats"]), b["one_beat"]
    beat_len = float(np.median(np.diff(beats)))
    lanes = layers.load(song_id)["lanes"]
    song_events = json.loads(ev.result_path(song_id).read_text(encoding="utf-8"))["events"]

    # 1. Measure: loud level and song length from the full mix; per-bar and per-beat level of every lane (dB vs loud)
    y = layers.load_mono(find_audio(song_id))
    duration = round(len(y) / SR, 3)
    loud_db = float(ev.db(layers.loud_level(layers.frame_rms(y))))
    n_bars = (len(beats) - one + 7) // 8
    bar_beats = [one + 8 * k for k in range(n_bars)]
    bar_times = [float(beats[i]) for i in bar_beats] + [duration]   # bar k runs bar_times[k] to bar_times[k + 1]
    bar_frames = librosa.time_to_frames(bar_times[:-1], sr=SR, hop_length=HOP)
    beat_frames = librosa.time_to_frames(beats, sr=SR, hop_length=HOP)
    bar_db, beat_db = {}, {}
    for lane, files in lanes.items():
        rms = lane_rms(files)
        bar_db[lane] = np.maximum(ev.db(bt.per_beat_level(rms, bar_frames)) - loud_db, FLOOR_DB)
        beat_db[lane] = ev.db(bt.per_beat_level(rms, beat_frames)) - loud_db
    who = who_sings(beat_db)

    # 2. Section starts (bar indices, 0 = bar 1): Ayhan's review, else the guess
    review = read_review(song_id, review_csv)
    if review:
        fixed_label = {min(max(s - 1, 0), n_bars - 1): lab for s, lab in review}   # bar number -> index, kept in the song
        fixed_label[0] = fixed_label.pop(min(fixed_label))   # the first section always starts at bar 1 (and 0.0 s)
        starts = sorted(fixed_label)
    else:
        X = np.column_stack([bar_db[k] for k in lanes])
        voice = np.max([bar_db[k] > PLAY_DB for k in VOCALS if k in bar_db] or [np.zeros(n_bars, bool)], axis=0)
        first_vocal = next((k for k in range(n_bars - 1) if voice[k] and voice[k + 1]), None)
        bounds = pull(peaks(novelty(X)), bar_times, beat_len, song_events)
        if first_vocal:
            bounds[first_vocal] = float("inf")   # the intro ends at the first vocal
        bounds = merge_short(bounds, n_bars)
        starts = [0] + sorted(bounds)
        strength = {0: None, **bounds}

    # 3. Each section: times, bars, label, confidence, lead instrument; call and response in each montuno
    sections, call_response = [], []
    for i, k in enumerate(starts):
        k_end = starts[i + 1] if i + 1 < len(starts) else n_bars   # first bar index after the section
        lo, hi = (0 if i == 0 else bar_beats[k]), (bar_beats[k_end] if k_end < n_bars else len(beats))
        sec_db = {lane: d[k:k_end] for lane, d in bar_db.items()}
        sec_turns = turns(who, lo, hi)
        if review:
            label, conf, reason = fixed_label[k], 1.0, ""
        else:
            n_turns = {w: sum(t["who"] == w for t in sec_turns) for w in VOCALS}
            is_intro = first_vocal is not None and k_end <= first_vocal
            label, conf, reason = label_for(sec_db, i == len(starts) - 1 and len(starts) > 1, is_intro,
                                            n_turns["lead"], n_turns["coro"])
            s = strength[k]   # None = song start, inf = first vocal
            boundary_conf = 1.0 if s is None or s == float("inf") else min(1.0, s / (2 * NOVELTY_DB))
            if boundary_conf < conf:
                conf, reason = boundary_conf, f"weak start boundary (novelty {s:.1f} dB, measured)"
        sec = {"start": 0.0 if i == 0 else round(bar_times[k], 3), "end": round(bar_times[k_end], 3),
               "start_bar": k + 1, "end_bar": k_end, "label": label, "confidence": round(float(conf), 2),
               "lead_instrument": lead_instrument(sec_db), "source": "review" if review else "guess"}
        if sec["confidence"] < LOW_CONFIDENCE:
            sec["reason"] = reason
        sections.append(sec)
        if label == "montuno":
            listed = []
            for t in sec_turns:
                bar, count = ev.place(*grid, beats[t["first"]])
                listed.append({"who": t["who"], "start": round(float(beats[t["first"]]), 3), "bar": int(bar),
                               "count": count, "counts": int(t["counts"])})
            per, text = usual(listed)
            call_response.append({"section_start_bar": k + 1, "turns": listed, "usual": per, "text": text})
    song_usual, song_text = usual([t for c in call_response for t in c["turns"]])

    result = {
        "id": song_id, "duration": duration, "bars": n_bars, "fixed": bool(review),
        "sections": sections,
        "singer_entries": singer_entries(beat_db, grid),
        "call_response": call_response,
        "usual_turns": {**song_usual, "text": song_text},
        "thresholds": {k: globals()[k] for k in THRESHOLD_NAMES},
        "labels": ("times, bars, levels, singer entries, turns and lead instrument are measured from the layers; "
                   "boundaries, section labels and confidence are guesses until Ayhan's review (source review = his)"),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")

    # 4. Report
    for s in sections:
        print(f"   {s['start']:7.2f}-{s['end']:7.2f} s  bars {s['start_bar']:>3}-{s['end_bar']:<3} {s['label']:<8} "
              f"conf {s['confidence']:.2f}  lead: {s['lead_instrument']}  ({s['source']})")
    print(f"   singer entries: {len(result['singer_entries'])}; montunos with turns: {len(call_response)}; {song_text}")
    print(f"DONE song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")


def main():
    parser = argparse.ArgumentParser(description="EO-07 sections and who leads for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="redo the sections file")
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
