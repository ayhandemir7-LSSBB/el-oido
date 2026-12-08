"""EO-04b cloud layers: 7 MVSep models (brass, woodwind, violin, piano, congas, bells, percussion) for one song."""
import argparse
import csv
import difflib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, quote_plus

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
from split_local import MONO_BELOW, all_strings, find_audio, find_tool, stereo_correlation, stop

API = "https://mvsep.com/api"
# (layer, exact MVSep name, render_id = sep_type, add_opt values) from MVSep's public list, 8 Dec 2026.
# add_opt values are each model's default_key. Never swap a model silently: the list is checked before the first job.
MODELS = [
    ("brass", "MVSep Brass (brass, other)", 107, {"add_opt1": "0"}),            # 0 = extract directly from mixture
    ("woodwind", "MVSep Woodwind (woodwind, other)", 108, {"add_opt1": "0"}),   # 0 = extract directly from mixture
    ("violin", "MVSep Violin (violin, other)", 65, {}),
    ("piano", "MVSep Piano (piano, other)", 29, {"add_opt1": "5"}),             # 5 = BS Roformer SW
    ("congas", "MVSep Congas (congas , other)", 94, {}),                        # space before the comma is MVSep's
    ("bells", "MVSep Bells (bells, other)", 95, {}),
    ("percussion", "MVSep Percussion (percussion, other)", 105, {}),
]
POLL_S = 10            # seconds between status checks
MAX_WAIT_S = 30 * 60   # give up on a job after 30 min
LOG = ROOT / "data" / "cloud_log.csv"
LOG_HEADER = ["time", "song", "layer", "model", "render_id", "status", "credits", "message"]
KEYS_SHOWN = False     # print the file entry keys of MVSep's reply once


def redact(text, key):
    # Replace the key (also URL-encoded) with *** in any text
    for k in {key, quote(key), quote_plus(key)} if key else []:
        text = text.replace(k, "***")
    return text


def answer(r):
    # JSON body of an MVSep reply, {} if it is not JSON
    try:
        body = r.json()
        return body if isinstance(body, dict) else {}
    except ValueError:
        return {}


def message(body):
    # MVSep's own message (failure reason), if any
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return data.get("message") or body.get("message") or "no message from MVSep"


def check_key(key):
    # Credits left on the account; raises "MVSep rejected the API key" for a bad key
    r = requests.get(f"{API}/app/user", params={"api_token": key}, timeout=30)
    body = answer(r)
    if r.status_code in (400, 401) or (r.status_code == 200 and not body.get("success")):
        raise RuntimeError(f"MVSep rejected the API key (HTTP {r.status_code})")
    if r.status_code != 200:
        raise RuntimeError(f"MVSep key check failed (HTTP {r.status_code})")
    return body["data"].get("premium_minutes")   # never print data.api_token or data.email


def load_algorithms():
    # MVSep's public model list (no key needed)
    r = requests.get(f"{API}/app/algorithms", timeout=60)
    r.raise_for_status()
    body = r.json()
    return body.get("data", []) if isinstance(body, dict) else body


def check_models(algorithms):
    # Every render_id must still exist with the exact name; returns {render_id: model entry}
    by_id = {a.get("render_id"): a for a in algorithms}
    names = sorted(str(a.get("name", "")) for a in algorithms)
    for layer, name, render_id, _ in MODELS:
        found = by_id.get(render_id)
        if found is None or found.get("name") != name:
            close = difflib.get_close_matches(name, names, n=5, cutoff=0.4)
            stop(f"ERROR: MVSep model '{name}' (render_id {render_id}) is gone or renamed "
                 f"(now: {found.get('name') if found else 'nothing'}). Closest names: {close}")
    print("MVSep models found:", ", ".join(f"{m[0]} ({m[2]})" for m in MODELS))
    return by_id


def create_job(key, audio_file, render_id, opts):
    # Start one separation; returns the job hash
    with open(audio_file, "rb") as f:
        r = requests.post(f"{API}/separation/create", files={"audiofile": f}, timeout=900,
                          data={"api_token": key, "sep_type": render_id, "output_format": 0, **opts})
    body = answer(r)
    if r.status_code == 401:
        raise RuntimeError("MVSep rejected the API key (HTTP 401)")
    if r.status_code != 200 or not body.get("success"):
        raise RuntimeError(f"job not created (HTTP {r.status_code}): {message(body)}")
    return body["data"]["hash"]


def get_job(job_hash):
    # Status of one job (no key needed)
    r = requests.get(f"{API}/separation/get", params={"hash": job_hash}, timeout=60)
    body = answer(r)
    if not body:
        raise RuntimeError(f"status check failed (HTTP {r.status_code})")
    return body


def download(url, dst):
    # Download to <name>.part, then rename (a broken download never looks finished)
    part = dst.with_name(dst.name + ".part")
    try:
        with requests.get(url, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        if part.stat().st_size == 0:
            raise RuntimeError("downloaded file is empty")
        part.rename(dst)
    finally:
        part.unlink(missing_ok=True)


def wait_for(job_hash, layer):
    # Poll every POLL_S seconds until done; returns the list of result files
    start = time.time()
    while time.time() - start < MAX_WAIT_S:
        body = get_job(job_hash)
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        if not body.get("success"):
            raise RuntimeError(f"job not found or expired: {message(body)}")
        status = body.get("status") or data.get("status")
        if status == "done":
            return data.get("files") or []
        if status in ("failed", "not_found"):
            raise RuntimeError(f"MVSep job {status}: {message(body)}")
        queue = f", queue position {data.get('current_order')} of {data.get('queue_count')}" if "queue_count" in data else ""
        print(f"  {layer}: {status}{queue} ({time.time() - start:.0f} s)")
        time.sleep(POLL_S)
    raise RuntimeError(f"gave up after {MAX_WAIT_S // 60} min, job not done")


def pick_file(files, out_key, label):
    # Download link of the instrument file (never "other"). Entry keys are not documented,
    # so we look for the instrument name in the entry's text values.
    global KEYS_SHOWN
    entries = list(files.values()) if isinstance(files, dict) else list(files)
    if entries and not KEYS_SHOWN:
        print("MVSep file entry keys:", sorted(entries[0]) if isinstance(entries[0], dict) else type(entries[0]).__name__)
        KEYS_SHOWN = True
    wanted = {out_key.lower(), label.lower()}

    def is_instrument(entry):
        for s in all_strings(entry):
            s = s.lower().strip()
            if s in wanted or any(re.search(rf"(^|[^a-z0-9]){re.escape(w)}[^a-z0-9]*\.(mp3|wav|flac)", s) for w in wanted):
                return True
        return False

    hits = [e for e in entries if is_instrument(e)]
    returned = [n for e in entries for s in all_strings(e) for n in re.findall(r"[^/?&=]+\.(?:mp3|wav|flac)", s)]
    if len(hits) != 1:
        raise RuntimeError(f"could not identify the {out_key} file ({len(hits)} matches); MVSep returned: {returned}")
    url = next((s for s in all_strings(hits[0]) if s.startswith("http")), None)
    if not url:
        raise RuntimeError(f"no download link in the {out_key} entry; MVSep returned: {returned}")
    return url


def make_upload(ffmpeg, audio, tmp):
    # FLAC copy of the song; mono mix when hard-panned (same rule as EO-04)
    flac = tmp / "song.flac"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(audio), "-vn", str(flac)], check=True)
    corr = stereo_correlation(flac)
    print(f"Stereo left/right correlation: {corr:.2f} (measured)")
    if corr < MONO_BELOW:
        mono = tmp / "song_mono.flac"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(flac),
                        "-af", "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1", str(mono)], check=True)
        print(f"Hard-panned stereo (correlation below {MONO_BELOW}): uploading a mono mix")
        return mono
    return flac


def song_seconds(ffprobe, audio):
    # Measured song length with ffprobe
    out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(audio)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def write_log(log_path, row):
    # Append one row per job (header on a new file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    new = not log_path.exists()
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LOG_HEADER)
        w.writerow(row)


def show(path):
    # Path relative to the repo root when possible (no personal paths in output)
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def run(n, out_dir, log_path, key, force=False):
    # One song into out_dir (stems/NN/cloud); returns the number of failed layers
    out_dir, log_path = Path(out_dir), Path(log_path)
    done = lambda layer: (out_dir / f"{layer}.mp3").is_file() and (out_dir / f"{layer}.mp3").stat().st_size > 0

    # 0. Key check first (a rejected key stops before anything is moved)
    try:
        print(f"MVSep credits left: {check_key(key)} (measured, from your account)")
    except Exception as e:
        stop(f"ERROR song {n}: {redact(str(e), key)}")

    # 1. --force: old files go to stems/NN/_removed/cloud_<time>/ (never deleted)
    if force and out_dir.exists():
        old = out_dir.parent / "_removed" / f"cloud_{datetime.now():%Y%m%d_%H%M%S}"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out_dir), str(old))
        print(f"Moved old cloud layers to {show(old)}")

    # 2. Skip finished layers
    todo = [m for m in MODELS if not done(m[0])]
    for layer, *_ in MODELS:
        if not any(m[0] == layer for m in todo):
            print(f"SKIP song {n} {layer}: {layer}.mp3 exists")
    if not todo:
        return 0

    # 3. Models, inputs
    models = check_models(load_algorithms())
    audio = find_audio(n)
    ffmpeg = find_tool("ffmpeg") or stop("ERROR: ffmpeg not found (install it with: brew install ffmpeg)")
    ffprobe = find_tool("ffprobe") or stop("ERROR: ffprobe not found (comes with ffmpeg)")
    seconds = song_seconds(ffprobe, audio)
    print(f"Song {n}: {audio.name}, {seconds:.1f} s (measured)")
    out_dir.mkdir(parents=True, exist_ok=True)

    # 4. One job at a time (free accounts run 1 at a time); a failed layer never stops the others
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        upload = make_upload(ffmpeg, audio, Path(tmp))
        for layer, name, render_id, opts in todo:
            start = time.time()
            try:
                model = models[render_id]
                outputs = model["outputs"] if isinstance(model["outputs"], dict) else json.loads(model["outputs"])
                out_key = next(k for k in outputs if k.lower() != "other")
                print(f"Song {n} {layer}: uploading to {name}")
                job = create_job(key, upload, render_id, opts)
                files = wait_for(job, layer)
                download(pick_file(files, out_key, outputs[out_key]), out_dir / f"{layer}.mp3")
                credits = max(1, math.floor(seconds * float(model["price_coefficient"]) / 60))
                took = time.time() - start
                write_log(log_path, [datetime.now().isoformat(timespec="seconds"), n, layer, name, render_id,
                                     "done", credits, f"{took:.0f} s; credits are an estimate"])
                print(f"DONE song {n} {layer}: {layer}.mp3 in {took:.0f} s (measured), about {credits} credits (estimate)")
            except Exception as e:
                reason = redact(str(e) or type(e).__name__, key)
                if isinstance(e, requests.RequestException):
                    reason = f"network error: {reason}"
                write_log(log_path, [datetime.now().isoformat(timespec="seconds"), n, layer, name, render_id,
                                     "error", "", reason])
                print(f"ERROR song {n} {layer}: {reason}")
                failed += 1

    ok = sum(done(m[0]) for m in MODELS)
    print(f"{'DONE' if not failed else 'FINISHED WITH ERRORS'} song {n}: {ok} of {len(MODELS)} cloud layers in {show(out_dir)}/")
    return failed


def main():
    sys.stdout.reconfigure(line_buffering=True)   # print lines at once
    parser = argparse.ArgumentParser(description="EO-04b cloud layers (MVSep) for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="redo all cloud layers")
    args = parser.parse_args()
    n = args.id

    # No key = cloud layers switch off cleanly (a key already set in the environment wins over .env)
    load_dotenv(ROOT / ".env")
    key = os.getenv("MVSEP_API_KEY", "").strip()
    if not key:
        print(f"SKIP song {n}: no MVSEP_API_KEY")
        return
    failed = run(n, ROOT / "stems" / f"{n:02d}" / "cloud", LOG, key, args.force)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
