"""EO-03 song list: load songs, build safe file names, match audio files, rename, undo, add songs."""
import csv
import difflib
import shutil
import subprocess
import unicodedata
import warnings
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent   # repo root (src/ is one level down)
SONGS_CSV = ROOT / "data" / "songs.csv"
AUDIO_EXT = {".mp3", ".m4a", ".mp4", ".wav", ".flac", ".aiff"}   # files we can use
PROTECTED_EXT = {".m4p"}                                  # copy-protected, unusable
SURE_SCORE = 0.9      # name score needed for a sure match (0 to 1)
MAX_DIFF_S = 10       # allowed length difference from Spotify, in seconds
LOG_HEADER = ["old_path", "new_path", "time"]


def nfc(text):
    # macOS can store accents as two characters (NFD); NFC makes them one
    return unicodedata.normalize("NFC", str(text))


def load_songs(csv_path=SONGS_CSV):
    # Read every column as text so ids like "01" or empty cells stay as they are
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    return df.apply(lambda col: col.map(nfc))


def clean(text):
    # Keep letters (accents too), digits, spaces, "." and "-"; collapse spaces
    text = nfc(text).replace("'", "").replace('"', "")
    text = "".join(c for c in text if c.isalnum() or c in " .-")
    return " ".join(text.split())


def safe_file_name(id, artist, title):
    # "NN - Artist - Title": first artist only, title without "(...)" and " - extra"
    first_artist = nfc(artist).split(",")[0]
    title = nfc(title).strip()
    if title.endswith(")") and "(" in title:
        title = title[:title.rfind("(")]          # 1. drop a trailing "(...)"
    title = title.split(" - ")[0]                 # 2. drop everything from the first " - "
    return f"{int(id):02d} - {clean(first_artist)} - {clean(title)}"


def to_seconds(mm_ss):
    # "02:57" -> 177; empty or bad text -> None
    try:
        minutes, seconds = str(mm_ss).split(":")
        return int(minutes) * 60 + int(seconds)
    except ValueError:
        return None


def real_length(path):
    # Measured length in seconds: librosa first, then ffprobe, else None
    try:
        import librosa
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return round(float(librosa.get_duration(path=str(path))), 1)
    except Exception:
        pass
    ffprobe = shutil.which("ffprobe") or next(
        (p for p in ["/opt/homebrew/bin/ffprobe", "/usr/local/bin/ffprobe"] if Path(p).exists()), None)
    if ffprobe:
        try:
            out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                  "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
            return round(float(out.stdout.strip()), 1)
        except Exception:
            pass
    return None


def find_audio(audio_dir=ROOT / "audio"):
    # Every file under audio/ (subfolders too, audio/_removed/ skipped)
    # Returns (usable, protected, other); hidden files like .gitkeep are ignored
    audio_dir = Path(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)
    usable, protected, other = [], [], []
    for p in sorted(audio_dir.rglob("*")):
        rel = p.relative_to(audio_dir)
        if not p.is_file() or rel.parts[0] == "_removed" or p.name.startswith("."):
            continue
        ext = p.suffix.lower()
        if ext in AUDIO_EXT:
            usable.append(p)
        elif ext in PROTECTED_EXT:
            protected.append(p)
        else:
            other.append(p)
    return usable, protected, other


def words(text):
    # Simple lower-case words without accents, for comparing names
    text = unicodedata.normalize("NFD", nfc(text).replace("'", "").casefold())
    text = "".join(c if c.isalnum() else " " for c in text if not unicodedata.combining(c))
    return text.split()


def read_tags(path):
    # Artist and title tags, if mutagen is installed and the file has them; else ""
    try:
        import mutagen
        tags = mutagen.File(str(path), easy=True)
        if tags:
            return " ".join(tags.get("artist", []) + tags.get("title", []))
    except Exception:
        pass
    return ""


def share_found(wanted, have):
    # Share of the wanted words found in have (small typos allowed via difflib)
    if not wanted:
        return 0.0
    hits = sum(1 for w in wanted if difflib.get_close_matches(w, have, n=1, cutoff=0.85))
    return hits / len(wanted)


def name_score(text, song):
    # 0 to 1: 70 % title words found, 30 % first-artist words found
    have = words(text)
    title_part = song["file_name"].split(" - ", 2)[-1]
    artist_part = song["file_name"].split(" - ", 2)[1]
    return round(0.7 * share_found(words(title_part), have) + 0.3 * share_found(words(artist_part), have), 2)


def best_song(path, songs):
    # Best song for one file: exact name first, then fuzzy name (file name or tags)
    stem = nfc(Path(path).stem)
    for _, song in songs.iterrows():
        if stem == song["file_name"]:
            return song, 1.0, "exact", False
    tags = read_tags(path)
    scored = [(max(name_score(stem, s), name_score(tags, s) if tags else 0), i) for i, s in songs.iterrows()]
    scored.sort(key=lambda x: -x[0])
    top_score, top_i = scored[0]
    tie = len(scored) > 1 and scored[1][0] == top_score     # two songs fit equally well
    return songs.loc[top_i], top_score, "fuzzy", tie


def match_files(files, songs, audio_dir=ROOT / "audio", measure=True):
    # One row per file: suggested song, score, length check, SURE or UNSURE with reasons
    audio_dir = Path(audio_dir)
    rows = []
    for p in files:
        try:
            song, score, how, tie = best_song(p, songs)
            spotify = to_seconds(song["spotify_length"])
            real = real_length(p) if measure else None
            diff = round(real - spotify, 1) if real is not None and spotify else None
            rows.append({"path": Path(p), "id": int(song["id"]), "file_name": song["file_name"],
                         "score": score, "how": how, "tie": tie, "real_s": real,
                         "spotify_s": spotify, "diff_s": diff})
        except Exception as e:
            print(f"ERROR: could not match {p}: {e}")
    # Count how many well-named files point at each song (more than one = duplicate)
    counts = {}
    for r in rows:
        if r["score"] >= SURE_SCORE:
            counts[r["id"]] = counts.get(r["id"], 0) + 1
    for r in rows:
        reasons = []
        if r["score"] < SURE_SCORE or r["tie"]:
            reasons.append("name")
        if counts.get(r["id"], 0) > 1:
            reasons.append("duplicate")
        if r["real_s"] is None:
            reasons.append("length unknown")
        elif r["diff_s"] is None or abs(r["diff_s"]) > MAX_DIFF_S:
            reasons.append("length off")
        r["status"] = "UNSURE" if reasons else "SURE"
        r["reasons"] = ", ".join(reasons)
        # Already right: exact name and in the root of audio/
        r["needs_rename"] = not (r["how"] == "exact" and r["path"].parent == audio_dir)
    return rows


def log_path(root=ROOT):
    return Path(root) / "data" / "rename_log.csv"


def rename_sure(matches, root=ROOT):
    # Move each SURE file to audio/<file_name><ext>; log every move; UNSURE files are never touched
    root = Path(root)
    audio_dir = root / "audio"
    log = log_path(root)
    log.parent.mkdir(parents=True, exist_ok=True)
    if not log.exists():
        with open(log, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(LOG_HEADER)
    renamed = []
    for m in matches:
        if m["status"] != "SURE" or not m["needs_rename"]:
            continue
        target = audio_dir / (m["file_name"] + m["path"].suffix)
        if target.exists():
            # Never overwrite: this file becomes UNSURE
            m["status"], m["reasons"] = "UNSURE", "target exists"
            print(f"SKIP: {target.name} already exists, {m['path'].name} left as is")
            continue
        try:
            shutil.move(str(m["path"]), str(target))
            with open(log, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([m["path"].relative_to(root).as_posix(),
                                        target.relative_to(root).as_posix(),
                                        datetime.now().isoformat(timespec="seconds")])
            renamed.append((m["path"].relative_to(audio_dir).as_posix(), target.name))
            m["path"] = target
        except Exception as e:
            print(f"ERROR: could not rename {m['path'].name}: {e}")
    return renamed


def undo(root=ROOT):
    # Move every logged file back to its old path, then clear the log (header kept)
    root = Path(root)
    log = log_path(root)
    if not log.exists():
        print("Nothing to undo: no rename_log.csv")
        return
    with open(log, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    failed = []
    for row in reversed(rows):   # newest first
        old, new = root / row["old_path"], root / row["new_path"]
        if new.exists() and not old.exists():
            old.parent.mkdir(parents=True, exist_ok=True)   # recreate subfolders
            shutil.move(str(new), str(old))
            print(f"Restored {row['old_path']}")
        else:
            print(f"ERROR: cannot restore {row['old_path']} (file moved or old name taken)")
            failed.append(row)
    # Keep only the rows that could not be restored, so nothing is lost
    with open(log, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_HEADER)
        writer.writeheader()
        writer.writerows(reversed(failed))


def file_check(songs, matches, root=ROOT):
    # Per song: found / missing / check length, matched file, measured length, difference
    rows = []
    for _, song in songs.iterrows():
        mine = [m for m in matches if m["id"] == int(song["id"]) and m["score"] >= SURE_SCORE]
        mine.sort(key=lambda m: -m["score"])
        row = {"id": int(song["id"]), "title": song["title"], "status": "missing", "matched_file": "",
               "real_length_s_measured": None, "spotify_length_s": to_seconds(song["spotify_length"]),
               "diff_s_measured": None}
        if mine:
            m = mine[0]
            ok = m["diff_s"] is not None and abs(m["diff_s"]) <= MAX_DIFF_S
            row.update(status="found" if ok else "check length",
                       matched_file=m["path"].relative_to(Path(root) / "audio").as_posix(),
                       real_length_s_measured=m["real_s"], diff_s_measured=m["diff_s"])
        rows.append(row)
    df = pd.DataFrame(rows)
    out = Path(root) / "data" / "file_check.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    return df


def add_song(title, artist, version="", spotify_length="", csv_path=SONGS_CSV):
    # Append a new song with the next free id and a safe file name; status "added"
    songs = load_songs(csv_path)
    new_id = max([int(i) for i in songs["id"]], default=0) + 1
    row = [new_id, nfc(title), nfc(artist), spotify_length, version,
           safe_file_name(new_id, artist, title), "added"]
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerow(row)
    return new_id
