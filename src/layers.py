"""EO-05 layer choice: which layers of one song are kept, how they form lanes, and flags to check."""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
from split_local import find_audio, find_tool

REVIEW_CSV = ROOT / "data" / "layer_review.csv"   # Ayhan's ratings (read only)
FLAGS_CSV = ROOT / "data" / "layer_flags.csv"
RESULTS = ROOT / "data" / "results"

# Defaults when Ayhan has not rated a layer (from the song #2 review). "*" = every other layer.
DEFAULTS = {
    "local": {"kit_kick": "drop", "kit_ride": "drop", "kit_crash": "drop", "*": "keep"},
    "cloud": {"bells": "drop", "percussion": "drop", "*": "keep"},   # from the #2 and #18 cloud review (D17)
}
SR = 22050              # sample rate for the analysis
HOP = 512               # frame step (about 23 ms)
ACTIVE_DB = -30         # a frame is "playing" above this level, relative to the song's loud level
LOUD_PERCENTILE = 95    # loud level = 95th percentile of the full song's frame RMS (the #2 review measure)
SILENT_SHARE = 0.02     # active in under 2% of the song = silent
BASS_PITCH_HZ = 150     # guitar median pitch under this joins the bass lane
PITCH_MAX_S = 90        # pitch is measured on at most 90 s of the guitar's loudest part
CORO_COPY = 0.95        # coro/vocals envelope correlation above this = coro is an almost-copy

# Lane of each local layer; vocals and drums are not lanes (their parts are), see lanes_for()
LANE_OF = {"lead": "lead", "coro": "coro", "kit_toms": "timbal", "kit_snare": "timbal", "kit_hh": "maracas",
           "kit_kick": "drums", "kit_ride": "drums", "kit_crash": "drums",
           "bass": "bass", "guitar": "guitar", "piano": "piano", "other": "other"}


def load_mono(path, sr=SR):
    # Any audio file (mp3, mp4, ...) -> mono float32 samples, decoded by ffmpeg
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found (install it with: brew install ffmpeg)")
    out = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True)
    return np.frombuffer(out.stdout, dtype=np.float32)


def frame_rms(y):
    import librosa
    return librosa.feature.rms(y=y, hop_length=HOP)[0]


def loud_level(mix_rms):
    # The song's loud level: 95th percentile of the full mix's frame RMS
    return float(np.percentile(mix_rms, LOUD_PERCENTILE))


def active_share(rms, loud):
    # Share of frames above -30 dB of the song's loud level (0 to 1)
    return float(np.mean(rms > loud * 10 ** (ACTIVE_DB / 20))) if len(rms) else 0.0


def guitar_pitch(y, sr=SR):
    # Median pitch (Hz) of the guitar's loudest 90 s, with librosa.pyin; None if nothing is pitched
    import librosa
    n = int(PITCH_MAX_S * sr)
    if len(y) > n:
        power = np.convolve(y.astype(np.float64) ** 2, np.ones(sr), mode="valid")[::sr]   # energy per 1 s window start
        sums = np.convolve(power, np.ones(PITCH_MAX_S), mode="valid")                     # energy of each 90 s window
        start = int(np.argmax(sums)) * sr
        y = y[start:start + n]
    f0, voiced, _ = librosa.pyin(y, fmin=40, fmax=800, sr=sr)
    f0 = f0[voiced & ~np.isnan(f0)]
    return float(np.median(f0)) if len(f0) else None


def read_review(song_id, review_csv=REVIEW_CSV):
    # {(source, layer): (rating, lane)} for this song; rating is keep/drop or ""; the lane column is optional
    out = {}
    if not Path(review_csv).exists():
        return out
    with open(review_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if (r.get("song_id") or "").strip() == str(song_id):
                key = ((r.get("source") or "").strip(), (r.get("layer") or "").strip())
                out[key] = ((r.get("rating") or "").strip().lower(), (r.get("lane") or "").strip())
    return out


def default_rating(source, layer):
    table = DEFAULTS.get(source, {})
    return table.get(layer, table.get("*", "keep"))


def choose(active, review):
    # active: {(source, layer): share 0..1}. Rating first, then default, then the silent rule (never over a rating).
    choice = {}
    for key, share in sorted(active.items()):
        rating, _ = review.get(key, ("", ""))
        if rating in ("keep", "drop"):
            choice[key] = {"rating": rating, "source": "review"}
        elif default_rating(*key) == "keep" and share < SILENT_SHARE:
            choice[key] = {"rating": "drop", "source": "silent"}
        else:
            choice[key] = {"rating": default_rating(*key), "source": "default"}
        choice[key]["active_pct"] = round(100 * share, 2)   # measured
    return choice


def lanes_for(song_id, choice, guitar_hz, review):
    # Returns lanes {lane: [files]}, mix_lanes (local lanes, each layer once), solo_lanes (kept cloud lanes)
    def path(source, layer):
        return f"stems/{song_id:02d}/{source}/{layer}.mp3"

    kept = [k for k, c in choice.items() if c["rating"] == "keep"]
    kit_kept = any(s == "local" and layer.startswith("kit_") for s, layer in kept)
    merged = guitar_hz is not None and guitar_hz < BASS_PITCH_HZ
    renames = {}
    lanes = {}
    for source, layer in sorted(kept):
        if source != "local" or layer == "vocals" or (layer == "drums" and kit_kept):
            continue   # vocals never a lane; drums only when no kit part is kept
        lane = LANE_OF.get(layer, layer)
        if layer == "guitar" and merged:
            lane = "bass"
        new_name = review.get((source, layer), ("", ""))[1]
        if new_name:
            renames[lane] = new_name   # Ayhan's "lane" column renames the lane for this song
        lanes.setdefault(lane, []).append(path(source, layer))
    lanes = {renames.get(lane, lane): files for lane, files in lanes.items()}
    mix_lanes = list(lanes)
    solo_lanes = []
    for source, layer in sorted(kept):
        if source == "cloud":
            lane = layer + "2" if layer in mix_lanes else layer   # clash with a local lane: piano -> piano2
            lanes[lane] = [path(source, layer)]
            solo_lanes.append(lane)
    return lanes, mix_lanes, solo_lanes


def flags_for(active, guitar_hz, coro_corr):
    # [(layer, reason)] so Ayhan only listens when needed; analysis goes on with the choice above
    def silent(layer):
        return ("local", layer) in active and active[("local", layer)] < SILENT_SHARE
    flags = []
    if silent("lead") and ("local", "vocals") in active and not silent("vocals"):
        flags.append(("lead", "lead silent while vocals play (karaoke failed)"))
    if coro_corr is not None and coro_corr > CORO_COPY:
        flags.append(("coro", f"coro an almost-copy of vocals (envelope correlation {coro_corr:.2f}, measured)"))
    if silent("bass") and not (guitar_hz is not None and guitar_hz < BASS_PITCH_HZ):
        flags.append(("bass", "bass silent while guitar is not bass-pitched"))
    if silent("drums"):
        flags.append(("drums", "drums silent"))
    return flags


def write_flags(song_id, flags, flags_csv=FLAGS_CSV):
    # Replace this song's rows only; other songs' rows stay
    rows = []
    if Path(flags_csv).exists():
        with open(flags_csv, newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if r["song"] != str(song_id)]
    rows += [{"song": str(song_id), "layer": layer, "reason": reason} for layer, reason in flags]
    Path(flags_csv).parent.mkdir(parents=True, exist_ok=True)
    with open(flags_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["song", "layer", "reason"])
        w.writeheader()
        w.writerows(rows)


def result_path(song_id, results_dir=RESULTS):
    return Path(results_dir) / f"{song_id:02d}_layers.json"


def load(song_id, results_dir=RESULTS):
    # The saved layer choice of one song (used by beats.py)
    return json.loads(result_path(song_id, results_dir).read_text(encoding="utf-8"))


def run(song_id, force=False, review_csv=REVIEW_CSV, results_dir=RESULTS, flags_csv=FLAGS_CSV):
    out = result_path(song_id, results_dir)
    if out.exists() and not force:
        print(f"SKIP song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out} exists")
        return
    files = {(src, p.stem): p for src in ["local", "cloud"]
             for p in sorted((ROOT / "stems" / f"{song_id:02d}" / src).glob("*.mp3"))}
    if not files:
        raise RuntimeError(f"no layers in stems/{song_id:02d}/ (run EO-04 first)")

    # 1. Measure: active share of every layer against the full song's loud level
    loud = loud_level(frame_rms(load_mono(find_audio(song_id))))
    active, env = {}, {}
    for key, p in files.items():
        y = load_mono(p)
        env[key] = frame_rms(y)
        active[key] = active_share(env[key], loud)
        if key == ("local", "guitar"):
            guitar_y = y
    guitar_hz = guitar_pitch(guitar_y) if ("local", "guitar") in files else None
    coro_corr = None
    if ("local", "coro") in env and ("local", "vocals") in env:
        a, b = env[("local", "coro")], env[("local", "vocals")]
        n = min(len(a), len(b))
        if a[:n].std() > 0 and b[:n].std() > 0:
            coro_corr = float(np.corrcoef(a[:n], b[:n])[0, 1])

    # 2. Choose, build lanes, flag
    review = read_review(song_id, review_csv)
    choice = choose(active, review)
    lanes, mix_lanes, solo_lanes = lanes_for(song_id, choice, guitar_hz, review)
    flags = flags_for(active, guitar_hz, coro_corr)

    result = {
        "id": song_id,
        "layers": {src: {layer: c for (s, layer), c in choice.items() if s == src} for src in ["local", "cloud"]},
        "guitar_pitch_hz": round(guitar_hz, 1) if guitar_hz else None,   # measured (pyin median)
        "coro_vocals_corr": round(coro_corr, 3) if coro_corr is not None else None,   # measured
        "bass_merged": guitar_hz is not None and guitar_hz < BASS_PITCH_HZ,
        "lanes": lanes, "mix_lanes": mix_lanes, "solo_lanes": solo_lanes,
        "flags": [{"layer": layer, "reason": reason} for layer, reason in flags],
        "check_layers": bool(flags),
        "labels": "active_pct, guitar_pitch_hz and coro_vocals_corr are measured; ratings with source default or silent are guesses",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    write_flags(song_id, flags, flags_csv)

    # 3. Report
    for (src, layer), c in sorted(choice.items()):
        print(f"   {src}/{layer:<10} {c['rating']:<4} ({c['source']}, active {c['active_pct']}% measured)")
    print(f"   guitar median pitch: {result['guitar_pitch_hz']} Hz (measured) -> bass merged: {result['bass_merged']}")
    print(f"   lanes: {list(lanes)}; mix: {mix_lanes}; solo: {solo_lanes}")
    for layer, reason in flags:
        print(f"   FLAG {layer}: {reason}")
    print(f"DONE song {song_id}: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")


def main():
    parser = argparse.ArgumentParser(description="EO-05 layer choice for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="redo the layer choice")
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
