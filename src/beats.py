"""EO-05 beats and the "1": beat grid, 1-8 counts (On2 style), a guess of the "1", Ayhan's fixes, a click file.

How the "1" is guessed (a first method, to tune with the 3 pilot taps):
  Every beat could be count 1 of the 8-count, so each of the 8 positions gets a score from 4 hints:
  - sections: a big change in sound (MFCC + chroma, 8 beats after vs 8 beats before) lands on a 1
  - singers: lead or coro starting after at least 8 quiet beats (2 bars) lands on a 1
  - timbal: a roll (2 to 8 busy beats of kit_toms, then quiet) ends on a 1
  - tumbao: bass and congas accent counts 4 and 8 most (this hint cannot tell 1 from 5; the others can)
  Each hint's 8 scores are scaled to 0..1 (best position = 1), then added with the weights in WEIGHTS.
  confidence = (best - second best) / best. runner_up = the second best position (often 4 beats off).
Ayhan's fixes in data/one_fixes.csv always win: "tap" rows (time of a "1" in seconds; rows saved
together share "at") set the "1" to the nearest beat, and their spacing fixes half or double speed;
later "shift" rows (+1 or -1 beat) add up.
"""
import argparse
import csv
import itertools
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
import layers
from split_local import find_audio, find_tool

FIXES_CSV = ROOT / "data" / "one_fixes.csv"   # song_id, kind, value, at (Ayhan's taps and shifts)
RESULTS = ROOT / "data" / "results"
SR = 22050
HOP = 512
START_BPM = 180              # where the beat tracker starts looking
SALSA_BPM = (150, 230)       # normal salsa range; below = double the grid, above = halve it
UNSURE_BELOW = 0.15          # guess: confidence under this = unsure, tap it. Tune with the 3 pilot taps.
WEIGHTS = {"sections": 1.0, "singers": 1.0, "timbal": 1.0, "tumbao": 1.0}   # guess, tune with the pilot taps
QUIET_BEATS = 8              # a singer entry needs this many quiet beats before it (2 bars)
CLICK_SR = 44100
SONG_GAIN_DB = -6            # the song under the clicks


# ---------- Beat grid ----------

def to_salsa_range(beats, onset_env=None):
    # Double (midpoints) below 150/min, halve above 230/min; returns (beats, flags)
    bpm = 60 / np.median(np.diff(beats))
    if bpm < SALSA_BPM[0]:
        mids = (beats[:-1] + beats[1:]) / 2
        return np.sort(np.concatenate([beats, mids])), [f"BPM {bpm:.0f} (measured) below {SALSA_BPM[0]}: grid doubled"]
    if bpm > SALSA_BPM[1]:
        # keep the half of the beats with the stronger onsets
        frames = np.clip((beats * SR / HOP).astype(int), 0, len(onset_env) - 1) if onset_env is not None else None
        phase = 0 if frames is None or onset_env[frames[0::2]].mean() >= onset_env[frames[1::2]].mean() else 1
        return beats[phase::2], [f"BPM {bpm:.0f} (measured) above {SALSA_BPM[1]}: grid halved"]
    return beats, []


def bpm_stats(beats):
    # Median BPM and the 5th to 95th percentile range (measured), each from 8 beats in a row:
    # single beat gaps jump between whole frames (23 ms), 8 beats smooth that out but still follow drift
    beats = np.asarray(beats)
    per_8 = 60 * 8 / (beats[8:] - beats[:-8]) if len(beats) > 8 else 60 / np.diff(beats)
    return round(float(np.median(per_8)), 1), [round(float(np.percentile(per_8, q)), 1) for q in (5, 95)]


# ---------- Ayhan's fixes (no audio needed) ----------

def read_fixes(song_id, fixes_csv=FIXES_CSV):
    # This song's rows of one_fixes.csv, in file order
    if not Path(fixes_csv).exists():
        return []
    with open(fixes_csv, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if (r.get("song_id") or "").strip() == str(song_id)]


def nearest(beats, t):
    return int(np.argmin(np.abs(np.asarray(beats) - t)))


def apply_fixes(beats, one_beat, rows):
    # Returns (beats, one_beat, one_source, flags). Taps saved together (same "at") form one group.
    beats = np.asarray(beats, dtype=float)
    source, flags = "guess", []
    for (kind, at), group in itertools.groupby(rows, key=lambda r: (r["kind"].strip(), r.get("at", ""))):
        values = [float(r["value"]) for r in group]
        if kind == "tap":
            idx = sorted(nearest(beats, t) for t in values)
            if len(idx) >= 2:
                spacing = float(np.median(np.diff(idx))) / 8   # taps should be 8 beats apart
                if 0.35 < spacing < 0.65:      # taps every 4 grid beats: the grid is at half speed
                    beats = np.sort(np.concatenate([beats, (beats[:-1] + beats[1:]) / 2]))
                    flags.append("taps: grid was half speed, doubled")
                elif 1.6 < spacing < 2.4:      # taps every 16 grid beats: the grid is at double speed
                    parity = int(np.round(np.mean([i % 2 for i in idx])))
                    beats = beats[parity::2]
                    flags.append("taps: grid was double speed, halved")
                idx = [nearest(beats, t) for t in values]
            votes = np.bincount([i % 8 for i in idx], minlength=8)
            one_beat, source = int(np.argmax(votes)), "tap"
        elif kind == "shift":
            one_beat, source = (one_beat + int(round(sum(values)))) % 8, "shift"
    return beats, int(one_beat) % 8, source, flags


def counts_for(n_beats, one_beat):
    # Count 1 to 8 of every beat (On2 style: 2 and 6 are the dance accents)
    return [(i - one_beat) % 8 + 1 for i in range(n_beats)]


# ---------- Guess of the "1" ----------

def per_beat_level(rms, beat_frames):
    # Mean frame RMS from each beat to the next
    edges = list(beat_frames) + [len(rms)]
    return np.array([rms[a:max(b, a + 1)].mean() if a < len(rms) else 0.0 for a, b in zip(edges[:-1], edges[1:])])


def per_beat_accent(env, beat_frames):
    # Strongest onset within 2 frames (about 50 ms) of each beat, relative to the layer's mean onset
    vals = np.array([env[max(0, f - 2):f + 3].max() if f < len(env) else 0.0 for f in beat_frames])
    return vals / (env.mean() + 1e-9)


def position_scores(evidence, counts=(1,)):
    # Score of each of the 8 positions: mean evidence on the beats that would be these counts
    e = np.asarray(evidence, dtype=float)
    scores = np.zeros(8)
    for p in range(8):
        on = [i for i in range(len(e)) if (i - p) % 8 + 1 in counts]
        scores[p] = e[on].mean() if on else 0.0
    return scores


def section_changes(y, beat_frames):
    # Evidence per beat: size of the sound change (8 beats after vs 8 before), peaks only
    import librosa
    feats = np.vstack([librosa.feature.mfcc(y=y, sr=SR, hop_length=HOP, n_mfcc=13),
                       librosa.feature.chroma_stft(y=y, sr=SR, hop_length=HOP)])
    sync = librosa.util.sync(feats, list(beat_frames), aggregate=np.mean)[:, :len(beat_frames)]
    sync = (sync - sync.mean(axis=1, keepdims=True)) / (sync.std(axis=1, keepdims=True) + 1e-9)
    n = sync.shape[1]
    nov = np.zeros(n)
    for i in range(8, n - 8):
        nov[i] = np.linalg.norm(sync[:, i:i + 8].mean(axis=1) - sync[:, i - 8:i].mean(axis=1))
    if not nov.any():
        return nov
    peak = np.array([nov[i] > 0 and nov[i] == nov[max(0, i - 4):i + 5].max() and nov[i] >= np.percentile(nov, 90)
                     for i in range(n)])
    return np.where(peak, nov, 0.0)


def entries(active):
    # 1 on each beat where a layer starts after QUIET_BEATS quiet beats
    return np.array([1.0 if active[i] and i >= QUIET_BEATS and not active[i - QUIET_BEATS:i].any() else 0.0
                     for i in range(len(active))])


def roll_ends(active):
    # 1 on the last beat of each roll: 2 to 8 busy beats in a row, then a quiet beat
    e = np.zeros(len(active))
    run = 0
    for i, a in enumerate(active):
        run = run + 1 if a else 0
        if a and 2 <= run <= 8 and (i + 1 == len(active) or not active[i + 1]):
            e[i] = 1.0
    return e


def guess_one(hints):
    # hints: {name: 8 scores}. Returns (one_beat, confidence, runner_up, total scores)
    total = np.zeros(8)
    for name, s in hints.items():
        if s.max() > s.min():
            total += WEIGHTS[name] * (s - s.min()) / (s.max() - s.min())   # scaled 0..1
    order = np.argsort(-total)
    best, second = total[order[0]], total[order[1]]
    confidence = float((best - second) / best) if best > 0 else 0.0
    return int(order[0]), round(confidence, 3), int(order[1]), total


def hint_scores(song_id, y_mix, beats, loud):
    # The 4 hints from the kept layers in NN_layers.json (a hint is skipped when its layers are dropped)
    import librosa
    lanes = layers.load(song_id)["lanes"]
    frames = librosa.time_to_frames(beats, sr=SR, hop_length=HOP)
    playing = loud * 10 ** (layers.ACTIVE_DB / 20)

    def lane_audio(files):
        ys = [layers.load_mono(ROOT / f) for f in files]
        n = min(len(v) for v in ys)
        return sum(v[:n] for v in ys)

    hints = {"sections": position_scores(section_changes(y_mix, frames))}
    singers = [lanes[k] for k in ["lead", "coro"] if k in lanes]
    if singers:
        ev = sum(entries(per_beat_level(layers.frame_rms(lane_audio(f)), frames) > playing) for f in singers)
        hints["singers"] = position_scores(ev)
    if "timbal" in lanes:
        toms = [f for f in lanes["timbal"] if "toms" in f] or lanes["timbal"]
        hints["timbal"] = position_scores(roll_ends(per_beat_level(layers.frame_rms(lane_audio(toms)), frames) > playing))
    groove = [lanes[k] for k in ["bass", "congas"] if k in lanes]
    if groove:
        ev = sum(per_beat_accent(librosa.onset.onset_strength(y=lane_audio(f), sr=SR, hop_length=HOP), frames)
                 for f in groove)
        hints["tumbao"] = position_scores(ev, counts=(4, 8))
    return hints


# ---------- Click file ----------

def write_click(audio, beats, counts, out):
    # The song at -6 dB, a strong click on every 1, a soft click on 2 and 6 (MP3 192 kbps)
    y = layers.load_mono(audio, CLICK_SR) * 10 ** (SONG_GAIN_DB / 20)
    t = np.arange(int(0.03 * CLICK_SR)) / CLICK_SR
    strong = 0.9 * np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 120)
    soft = 0.35 * np.sin(2 * np.pi * 1000 * t) * np.exp(-t * 120)
    for b, c in zip(beats, counts):
        click = strong if c == 1 else soft if c in (2, 6) else None
        i = int(b * CLICK_SR)
        if click is not None and i < len(y):
            y[i:i + len(click)] += click[:len(y) - i]
    y = np.clip(y, -1, 1).astype(np.float32)
    subprocess.run([find_tool("ffmpeg"), "-y", "-v", "error", "-f", "f32le", "-ar", str(CLICK_SR), "-ac", "1",
                    "-i", "-", "-b:a", "192k", str(out)], input=y.tobytes(), check=True)


# ---------- One song ----------

def result_path(song_id, results_dir=RESULTS):
    return Path(results_dir) / f"{song_id:02d}_beats.json"


def run(song_id, force=False, fixes_csv=FIXES_CSV, results_dir=RESULTS):
    import librosa
    out = result_path(song_id, results_dir)
    if out.exists() and not force:
        print(f"SKIP song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out} exists")
        return
    if not layers.result_path(song_id).exists():
        print(f"song {song_id}: no layer choice yet, running layers first")
        layers.run(song_id)

    # 1. Beat grid on the full mix (each beat keeps its own time, so tempo drift is followed)
    audio = find_audio(song_id)
    y = layers.load_mono(audio)
    onset_env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)
    _, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=SR, hop_length=HOP,
                                       start_bpm=START_BPM, units="time")
    if len(beats) < 16:
        raise RuntimeError(f"only {len(beats)} beats found")
    raw_bpm = 60 / np.median(np.diff(beats))
    beats, flags = to_salsa_range(np.asarray(beats), onset_env)

    # 2. Guess the "1"
    loud = layers.loud_level(layers.frame_rms(y))
    hints = hint_scores(song_id, y, beats, loud)
    guess, confidence, runner_up, total = guess_one(hints)
    guess_time = float(beats[guess])

    # 3. Ayhan's fixes win
    beats, one_beat, source, fix_flags = apply_fixes(beats, guess, read_fixes(song_id, fixes_csv))
    flags += fix_flags
    bpm, bpm_range = bpm_stats(beats)
    if not SALSA_BPM[0] <= bpm <= SALSA_BPM[1]:
        flags.append(f"BPM {bpm} (measured) still outside {SALSA_BPM[0]}-{SALSA_BPM[1]}: tap to fix")
    counts = counts_for(len(beats), one_beat)
    unsure = source == "guess" and confidence < UNSURE_BELOW

    result = {
        "id": song_id, "bpm_median": bpm, "bpm_range": bpm_range, "bpm_tracker": round(float(raw_bpm), 1),
        "beats": [round(float(b), 3) for b in beats], "one_beat": one_beat, "counts": counts,
        "one_source": source, "confidence": confidence, "runner_up": runner_up, "unsure": unsure,
        "guess_one_beat": guess, "guess_one_time": round(guess_time, 3),
        "scores": [round(float(s), 3) for s in total], "hints": sorted(hints), "flags": flags,
        "labels": "beats and BPM measured (librosa); guess_one_beat, confidence, runner_up and scores are estimates",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    click = ROOT / "stems" / f"{song_id:02d}" / "check_click.mp3"
    write_click(audio, beats, counts, click)

    print(f"   BPM {bpm} (measured), range {bpm_range[0]}-{bpm_range[1]}, {len(beats)} beats")
    print(f"   hints: {sorted(hints)}; scores {result['scores']} (estimate)")
    print(f"   guess: first 1 on beat {guess} ({guess_time:.2f} s), confidence {confidence} (estimate), "
          f"runner-up beat {runner_up} ({(runner_up - guess) % 8} beats later)")
    print(f"   \"1\": beat {one_beat} from {source}" + ("  -> UNSURE, tap it" if unsure else ""))
    for f in flags:
        print(f"   FLAG {f}")
    print(f"DONE song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}, "
          f"{click.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description='EO-05 beats and the "1" for one song')
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="redo beats and the click file")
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
