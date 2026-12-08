"""Mute and solo: mix the chosen lanes of a song into one MP3 with ffmpeg.

Each mix is made once and saved in stems/NN/mixes/ (git-ignored, like all layers), so the next time it plays at once.
The lanes in the song map's "mix_lanes" add up to the whole song; with all of them on, the app plays the original file.
"""
import hashlib
import os
import shutil
import subprocess
import threading
from pathlib import Path


def find_ffmpeg():
    # ffmpeg on PATH or in the usual Homebrew places
    return shutil.which("ffmpeg") or next(
        (p for p in ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"] if Path(p).exists()), None)


def make_mix(root, song, lanes):
    """Path of an MP3 with only these lanes, or None when they are the whole song (play the original file)."""
    root = Path(root)
    lanes = sorted(set(lanes) & set(song["layer_files"]))
    if not lanes:
        raise ValueError("no lanes to play")
    if set(lanes) == set(song["mix_lanes"]):
        return None
    files = [root / f for lane in lanes for f in song["layer_files"][lane]]
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise FileNotFoundError(f"song {song['id']}: missing layer files {missing} (run EO-04 for this song)")
    if len(files) == 1:
        return files[0]                                   # one layer: play its own file
    # The name changes when a layer file is redone, so an old mix is never played by mistake
    key = "+".join(f"{f.name}:{f.stat().st_mtime_ns}" for f in files)
    out = root / "stems" / f"{song['id']:02d}" / "mixes" / f"{hashlib.md5(key.encode()).hexdigest()[:12]}.mp3"
    if out.is_file():
        return out
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found (install it with: brew install ffmpeg)")
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.stem}.{os.getpid()}.{threading.get_ident()}.part.mp3")   # own temp name per run
    inputs = [x for f in files for x in ("-i", str(f))]
    mix = f"amix=inputs={len(files)}:normalize=0,alimiter=limit=0.95"   # add the layers at their own level, no clipping
    subprocess.run([ffmpeg, "-v", "error", "-y", *inputs, "-filter_complex", mix, "-b:a", "192k", str(part)], check=True)
    part.replace(out)          # finished: give it the real name (a half file never gets it)
    return out
