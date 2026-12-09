"""EO-13 lyrics: the sung words of one song (Spanish) with an English line under each, from the vocals stem.

  lyrics.py --id N [--force]

Input: stems/NN/local/vocals.mp3, else lead.mp3 + coro.mp3 added up (whichever exist), at 16 kHz. No vocals stem = SKIP.
Whisper runs on this laptop (faster-whisper, nothing is uploaded). Model from LYRICS_MODEL in .env (default "medium";
the "turbo" models do not translate), on the cpu with int8.
  - pass 1 transcribes (Spanish, word times); a segment over MAX_WORDS words is split into lines of at most MAX_WORDS
    words, each time at the longest pause between two words
  - pass 2 translates (English); each English segment goes to the Spanish line it overlaps most in time (several on one
    line are joined); a line with none gets ""
  - EO-15: when pass 1 gives nothing (the voice filter dropped the whole stem, as on #1), both passes run again with the
    voice filter off
Output: data/results/NN_lyrics.json {"id", "source", "model", "language", "lines": [{"start", "end", "text", "en"}]},
times in seconds. Lyrics are copyrighted: the file is git-ignored and this script prints only counts, never the words.
Whisper's words are a guess (music bleeds into the vocals stem); the times are Whisper's estimate.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
sys.path.insert(0, str(ROOT / "src"))
import layers

RESULTS = ROOT / "data" / "results"
STEMS = ROOT / "stems"
SR = 16000            # Whisper takes 16 kHz mono
MAX_WORDS = 8         # longest line on screen
MODELS = {}           # model name -> loaded model (loaded once per run)


def model_name():
    return os.getenv("LYRICS_MODEL", "").strip() or "medium"


def transcribe(audio, task, vad=True):
    # The one call to Whisper: task "transcribe" (Spanish) or "translate" (English); vad=False turns the voice filter off.
    # Returns [{"start", "end", "text", "words": [{"start", "end", "word"}]}]. The notebook swaps in a fake.
    from faster_whisper import WhisperModel
    name = model_name()
    if name not in MODELS:
        MODELS[name] = WhisperModel(name, device="cpu", compute_type="int8")
    segments, _ = MODELS[name].transcribe(audio, language="es", task=task, vad_filter=vad,
                                          condition_on_previous_text=False, word_timestamps=task == "transcribe")
    return [{"start": s.start, "end": s.end, "text": s.text.strip(),
             "words": [{"start": w.start, "end": w.end, "word": w.word} for w in (s.words or [])]} for s in segments]


def vocals_audio(song_id, stems=STEMS):
    # (16 kHz samples, files used) or (None, []) when the song has no vocals stem
    folder = Path(stems) / f"{song_id:02d}" / "local"
    files = [folder / "vocals.mp3"] if (folder / "vocals.mp3").exists() else \
        [p for p in [folder / "lead.mp3", folder / "coro.mp3"] if p.exists()]
    if not files:
        return None, []
    ys = [layers.load_mono(p, sr=SR) for p in files]
    n = min(len(y) for y in ys)
    return sum(y[:n] for y in ys).astype(np.float32), files


def split_words(words):
    # At most MAX_WORDS words per line: split at the longest pause between two words, again until every part fits
    if len(words) <= MAX_WORDS:
        return [words]
    gaps = [words[i + 1]["start"] - words[i]["end"] for i in range(len(words) - 1)]
    cut = gaps.index(max(gaps)) + 1
    return split_words(words[:cut]) + split_words(words[cut:])


def lines_of(segments):
    # Spanish lines from pass 1: one line per segment, or per part of a long segment
    out = []
    for s in segments:
        words = s.get("words") or []
        if len(words) <= MAX_WORDS:
            out.append({"start": s["start"], "end": s["end"], "text": s["text"].strip()})
            continue
        for part in split_words(words):
            out.append({"start": part[0]["start"], "end": part[-1]["end"],
                        "text": "".join(w["word"] for w in part).strip()})
    return [ln for ln in out if ln["text"]]


def add_english(lines, english):
    # Each English segment goes to the line it overlaps most in time; no overlap at all = left out
    found = [[] for _ in lines]
    for e in english:
        overlap = [min(e["end"], ln["end"]) - max(e["start"], ln["start"]) for ln in lines]
        if overlap and max(overlap) > 0:
            found[overlap.index(max(overlap))].append(e["text"].strip())
    return [dict(ln, en=" ".join(t for t in texts if t)) for ln, texts in zip(lines, found)]


def result_path(song_id, results_dir=RESULTS):
    return Path(results_dir) / f"{song_id:02d}_lyrics.json"


def run(song_id, force=False, results_dir=RESULTS, stems=STEMS):
    out = result_path(song_id, results_dir)
    if out.exists() and not force:
        print(f"SKIP song {song_id}: {out.name} exists")
        return
    audio, files = vocals_audio(song_id, stems)
    if audio is None:
        print(f"SKIP song {song_id}: no vocals stem (stems/{song_id:02d}/local/vocals.mp3, lead.mp3 or coro.mp3; run local first)")
        return
    print(f"song {song_id}: vocals from {', '.join(p.name for p in files)}, model {model_name()} (first run downloads it)")
    spanish, note = transcribe(audio, "transcribe"), ""
    if spanish:
        english = transcribe(audio, "translate")
    else:   # EO-15: the voice filter heard nothing (it can drop a whole stem), so try again without it
        print(f"song {song_id}: the voice filter heard nothing, trying again without it")
        spanish, note = transcribe(audio, "transcribe", vad=False), " (voice filter off)"
        english = transcribe(audio, "translate", vad=False)
    lines = add_english(lines_of(spanish), english)
    lines = [{"start": round(float(ln["start"]), 2), "end": round(float(ln["end"]), 2), "text": ln["text"],
              "en": ln["en"]} for ln in lines]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"id": song_id, "source": "whisper", "model": model_name(), "language": "es",
                               "lines": lines}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"DONE song {song_id}: {out.name}, {len(lines)} lines, {sum(bool(ln['en']) for ln in lines)} with English{note}")


def main():
    parser = argparse.ArgumentParser(description="EO-13 lyrics (Spanish and English) for one song")
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="transcribe again")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        run(args.id, args.force)
    except SystemExit:
        raise
    except Exception as e:
        print(f"ERROR song {args.id}: {type(e).__name__}: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
