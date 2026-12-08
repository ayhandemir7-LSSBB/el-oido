"""EO-04 local layers: Demucs 6 stems, karaoke (lead, coro) and DrumSep (kit parts) for one song."""
import argparse
import difflib
import logging
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
from songs import AUDIO_EXT, load_songs, nfc

KARAOKE = "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"
DRUMSEP = "MDX23C-DrumSep-aufr33-jarredou.ckpt"
SWAP_LEAD_CORO = False      # set True if lead and coro come out the wrong way round
DEMUCS_STEMS = ["vocals", "drums", "bass", "piano", "guitar", "other"]
FIXED_LAYERS = DEMUCS_STEMS + ["lead", "coro"]   # plus at least one kit_*.mp3
MODEL_DIR = ROOT / "stems" / "_models"           # audio-separator models (git-ignored)
MONO_BELOW = 0.2   # guess: left/right correlation below this = hard-panned stereo, use mono instead


def stop(message):
    # Clear message, exit code 1, no traceback
    print(message)
    sys.exit(1)


def find_tool(name):
    # ffmpeg / ffprobe on PATH or in the usual Homebrew places
    return shutil.which(name) or next(
        (p for p in [f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"] if Path(p).exists()), None)


def find_audio(song_id):
    # songs.csv row -> audio/<file_name><ext>
    songs = load_songs()
    rows = [r for _, r in songs.iterrows() if r["id"].strip().isdigit() and int(r["id"]) == song_id]
    if not rows:
        stop(f"ERROR song {song_id}: id not found in data/songs.csv")
    name = rows[0]["file_name"]
    files = [p for p in sorted((ROOT / "audio").glob("*"))
             if p.is_file() and p.suffix.lower() in AUDIO_EXT and nfc(p.stem) == name]
    if not files:
        stop(f"ERROR song {song_id}: no audio file for '{name}' in audio/ (any of {sorted(AUDIO_EXT)})")
    return files[0]


def all_layers_exist(local):
    # The 8 fixed layers and at least one kit part, none empty
    fixed = all((local / f"{n}.mp3").is_file() and (local / f"{n}.mp3").stat().st_size > 0 for n in FIXED_LAYERS)
    kits = [p for p in local.glob("kit_*.mp3") if p.stat().st_size > 0]
    return fixed and len(kits) > 0


def all_strings(obj):
    # Every text inside nested dicts and lists (the model list changes shape between versions)
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for k, v in obj.items() for s in all_strings(k) + all_strings(v)]
    if isinstance(obj, (list, tuple)):
        return [s for v in obj for s in all_strings(v)]
    return []


def check_models():
    # Both models must be in audio-separator's supported list; never swap one silently
    from audio_separator.separator import Separator
    try:
        listing = Separator(info_only=True, log_level=logging.WARNING).list_supported_model_files()
    except Exception as e:
        stop(f"ERROR: could not read the audio-separator model list: {e}")
    names = {Path(s).name for s in all_strings(listing)
             if s.lower().endswith((".ckpt", ".onnx", ".pth", ".th", ".yaml"))}
    for model in [KARAOKE, DRUMSEP]:
        if model not in names:
            close = difflib.get_close_matches(model, sorted(names), n=5, cutoff=0.4)
            stop(f"ERROR: model {model} is not supported by this audio-separator. Closest names: {close}")
    print("Models found in the supported list:", KARAOKE, DRUMSEP)


def stereo_correlation(wav):
    # Correlation of the left and right channel (1 = mono, near 0 = nothing in the centre)
    import numpy as np
    import soundfile as sf
    y, _ = sf.read(str(wav), dtype="float32", always_2d=True)
    if y.shape[1] < 2 or y[:, 0].std() == 0 or y[:, 1].std() == 0:
        return 1.0
    return float(np.corrcoef(y[:, 0], y[:, 1])[0, 1])


def to_mp3(ffmpeg, src, dst):
    # Any audio file -> MP3 at 192 kbps
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-b:a", "192k", str(dst)], check=True)


def separate(model, in_file, out_dir):
    # One audio-separator run; returns {lower-case stem name: wav file}
    from audio_separator.separator import Separator
    out_dir.mkdir(parents=True, exist_ok=True)
    sep = Separator(output_dir=str(out_dir), model_file_dir=str(MODEL_DIR),
                    output_format="WAV", log_level=logging.WARNING)
    sep.load_model(model_filename=model)
    sep.separate(str(in_file))
    parts = {}
    for p in out_dir.glob("*.wav"):
        found = re.search(r"_\(([^)]+)\)_", p.name)   # file name looks like "vocals_(Vocals)_model.wav"
        if found:
            parts[found.group(1).lower()] = p
    return parts


def run_demucs(wav, out_dir, device):
    # Demucs 6 stems as MP3 192 kbps; if mps fails, try once more on cpu
    def cmd(d):
        return [sys.executable, "-m", "demucs", "-n", "htdemucs_6s", "-d", d,
                "--mp3", "--mp3-bitrate", "192", "-o", str(out_dir), str(wav)]
    if subprocess.run(cmd(device)).returncode != 0:
        if device != "mps":
            raise RuntimeError(f"Demucs failed on {device}")
        print("Demucs failed on mps, retrying on cpu")
        if subprocess.run(cmd("cpu")).returncode != 0:
            raise RuntimeError("Demucs failed on cpu too")
    return out_dir / "htdemucs_6s" / wav.stem


def main():
    sys.stdout.reconfigure(line_buffering=True)   # print lines at once, in order with the tools
    parser = argparse.ArgumentParser(description="EO-04 local layers for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="redo all local layers")
    args = parser.parse_args()
    n = args.id
    song_dir = ROOT / "stems" / f"{n:02d}"
    local = song_dir / "local"

    # 1. Skip songs already done
    if local.exists() and all_layers_exist(local) and not args.force:
        print(f"SKIP song {n}: all local layers exist")
        return

    # 2. Inputs and tools
    audio = find_audio(n)
    ffmpeg = find_tool("ffmpeg") or stop("ERROR: ffmpeg not found (install it with: brew install ffmpeg)")
    check_models()
    import torch
    device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Song {n}: {audio.name}")
    print(f"Device: {device}")

    # 3. Old or half-done layers go to stems/_removed/ (never deleted)
    if local.exists():
        old = ROOT / "stems" / "_removed" / f"{n:02d}_local_{datetime.now():%Y%m%d_%H%M%S}"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(local), str(old))
        print(f"Moved old layers to {old.relative_to(ROOT)}")
    local.mkdir(parents=True)

    tmp = song_dir / "_tmp"   # our own temp files, removed at the end
    start = time.time()
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        wav = tmp / "song.wav"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(audio), str(wav)], check=True)

        # Hard-panned stereo (e.g. old recordings, parts left or right, nothing in the centre)
        # makes Demucs lose the bass and the karaoke model lose the lead: use mono for those songs
        corr = stereo_correlation(wav)
        print(f"Stereo left/right correlation: {corr:.2f} (measured)")
        if corr < MONO_BELOW:
            mono = tmp / "song_mono.wav"
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(wav),
                            "-af", "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1", str(mono)], check=True)
            wav = mono
            print(f"Hard-panned stereo (correlation below {MONO_BELOW}): layers made from a mono mix")

        # Run 1: Demucs 6 stems
        t = time.time()
        folder = run_demucs(wav, tmp / "demucs", device)
        for name in DEMUCS_STEMS:
            shutil.move(str(folder / f"{name}.mp3"), str(local / f"{name}.mp3"))
        print(f"Demucs time: {time.time() - t:.0f} s (measured)")

        # Run 2: karaoke on the vocals -> lead and coro
        t = time.time()
        parts = separate(KARAOKE, local / "vocals.mp3", tmp / "karaoke")
        lead_key = next((k for k in ["vocals", "karaoke"] if k in parts), None)   # lead voice
        coro_key = next((k for k in parts if k != lead_key), None)   # instrumental / backing
        if lead_key not in parts or coro_key is None:
            raise RuntimeError(f"karaoke outputs not as expected: {sorted(parts)}")
        targets = {"lead": lead_key, "coro": coro_key}
        if SWAP_LEAD_CORO:
            targets = {"lead": coro_key, "coro": lead_key}
            print("SWAP_LEAD_CORO is True: lead and coro swapped")
        for layer, key in targets.items():
            to_mp3(ffmpeg, parts[key], local / f"{layer}.mp3")
            print(f"Karaoke output '{key}' -> {layer}.mp3")
        print(f"Karaoke time: {time.time() - t:.0f} s (measured)")

        # Run 3: DrumSep on the drums -> kit_<part>
        t = time.time()
        parts = separate(DRUMSEP, local / "drums.mp3", tmp / "drumsep")
        if not parts:
            raise RuntimeError("DrumSep wrote no parts")
        for key, wav_part in sorted(parts.items()):
            part = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
            to_mp3(ffmpeg, wav_part, local / f"kit_{part}.mp3")
            print(f"DrumSep output '{key}' -> kit_{part}.mp3")
        print(f"DrumSep time: {time.time() - t:.0f} s (measured)")
    except Exception as e:
        stop(f"ERROR song {n}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    size_mb = sum(p.stat().st_size for p in local.rglob("*") if p.is_file()) / 1024 / 1024
    print(f"Total time: {time.time() - start:.0f} s (measured)")
    print(f"Disk size stems/{n:02d}/local: {size_mb:.1f} MB (measured)")
    print(f"DONE song {n}: {len(list(local.glob('*.mp3')))} layers in stems/{n:02d}/local/")


if __name__ == "__main__":
    main()
