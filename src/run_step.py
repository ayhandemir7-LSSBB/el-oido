"""EO-09 run one pipeline step for one song (n8n calls this, one Execute Command node per step).

  run_step.py STEP --id N [--force] [--from-step S] [--skip-cloud]
  run_step.py --songs      prints a JSON list of song ids with audio, pilots first

Steps in order: local, cloud, layers, beats, events, sections, map, lyrics (EO-13).
  - a step before --from-step, or cloud with --skip-cloud: skip, the script is not run
  - a step at or after --from-step runs with --force ("re-run from here"); --force forces every step that runs
  - EO-16: lyrics are forced by --from-step only when it is local or lyrics (moving the "1" keeps the lyrics)
Status: failed (exit code not 0); skip (exit 0, a line starts with SKIP and no line starts with DONE); else done.
One row per call goes to data/run_log.csv. Prints the last 20 output lines, then "STATUS done|skip|failed".
Always exits 0, so n8n can read the output.
"""
import argparse
import contextlib
import csv
import io
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
from songs import load_songs
from split_local import find_audio

STEPS = {"local": "split_local.py", "cloud": "split_cloud.py", "layers": "layers.py", "beats": "beats.py",
         "events": "events.py", "sections": "sections.py", "map": "song_map.py",
         "lyrics": "lyrics.py"}   # in pipeline order
PILOTS = [2, 18, 49]
LYRICS_FROM = ["local", "lyrics"]       # lyrics come from the vocals stem only; the "1" does not change them (EO-16)
SRC = ROOT / "src"                      # where the step scripts are (the notebook points this at fake ones)
LOG = ROOT / "data" / "run_log.csv"
LOG_HEADER = ["song", "step", "status", "seconds", "when"]
TAIL = 20                               # lines shown to n8n (Demucs progress bars would overflow its buffer)


def run(step, song_id, force=False, from_step=None, skip_cloud=False):
    # Run one step for one song; returns (status, output lines)
    names = list(STEPS)
    start = time.time()
    if from_step and names.index(step) < names.index(from_step):
        status, lines = "skip", [f"SKIP song {song_id} {step}: before from_step {from_step}"]
    elif step == "cloud" and skip_cloud:
        status, lines = "skip", [f"SKIP song {song_id} cloud: skip_cloud is on"]
    else:
        if step == "lyrics":
            force = force or from_step in LYRICS_FROM   # EO-16: a sync after the "1" moves keeps the lyrics
        else:
            force = force or bool(from_step)   # from_step means re-run from here on
        cmd = [sys.executable, str(SRC / STEPS[step]), "--id", str(song_id)] + (["--force"] if force else [])
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        lines = [line for line in (p.stdout + p.stderr).splitlines() if line.strip()]
        if p.returncode != 0:
            status = "failed"
        elif any(line.startswith("SKIP") for line in lines) and not any(line.startswith("DONE") for line in lines):
            status = "skip"
        else:
            status = "done"
    # One row per call in data/run_log.csv (header when the file is new)
    new_file = not LOG.exists()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(LOG_HEADER)
        w.writerow([song_id, step, status, round(time.time() - start, 1), datetime.now().isoformat(timespec="seconds")])
    return status, lines


def has_audio(song_id):
    # The pipeline's own lookup (split_local.find_audio); it prints and exits when there is no file
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            find_audio(song_id)
            return True
        except SystemExit:
            return False


def song_ids(has=has_audio):
    # Song ids with an audio file: pilots first, then the rest in order
    ids = sorted(int(r["id"]) for _, r in load_songs().iterrows() if r["id"].strip().isdigit())
    found = [n for n in ids if has(n)]
    return [n for n in PILOTS if n in found] + [n for n in found if n not in PILOTS]


def main(argv=None):
    parser = argparse.ArgumentParser(description="EO-09 one pipeline step for one song (for n8n)")
    parser.add_argument("step", nargs="?", choices=list(STEPS))
    parser.add_argument("--id", type=int)
    parser.add_argument("--force", action="store_true", help="force every step that runs")
    parser.add_argument("--from-step", choices=list(STEPS), help="skip the steps before, force this one and later")
    parser.add_argument("--skip-cloud", action="store_true", help="skip the cloud layers step")
    parser.add_argument("--songs", action="store_true", help="print the song ids with audio as JSON")
    args = parser.parse_args(argv)
    if args.songs:
        print(json.dumps(song_ids()))
        return
    if not args.step or args.id is None:
        print("ERROR: give a step and --id N")
        print("STATUS failed")
        return
    try:
        status, lines = run(args.step, args.id, args.force, args.from_step, args.skip_cloud)
    except Exception as e:   # for example data/run_log.csv open in another program
        status, lines = "failed", [f"ERROR song {args.id} {args.step}: {e}"]
    if lines:
        print("\n".join(lines[-TAIL:]))
    print(f"STATUS {status}")


if __name__ == "__main__":
    main()
