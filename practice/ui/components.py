"""El Oído components (design C, locked 8 Dec 2026).

Each *_html function turns a song map (fields in README.md) into HTML. They are plain functions, so they are
easy to check. Each make_* function wraps that HTML in gr.HTML with the small piece of JavaScript it needs.

How the pieces talk to each other in the browser:
- the player sends an "eo-time" event while it plays; the lanes flow and the count card follow it
- the moments list sends an "eo-seek" event; the player jumps there (lead_in) and plays
- the song map (overview) sends "eo-seek" too, to the "1" of the 8-count tapped, and its playhead follows "eo-time"
- the play button stays reachable: a mini player (play or pause, time, −2×8) is pinned to the bottom of the screen while the player is scrolled out of view
- a lane with levels (one per 8-count) is drawn as blocks, darker where it plays louder; without levels, on/off spans
- the lyrics card follows "eo-time" (1 line before, the line sung now, 3 after; English bold, Spanish grey); a tapped line sends "eo-seek"
- a player in a hidden tab ignores "eo-seek" and "eo-mix", so the Song tab and Draw can each have a player
- the lanes (mute and solo) call Python's mix_layers() and send an "eo-mix" event; the player swaps to that mix
- the count card (shift the "1"), the answer grid and the "Use current spot" button send a click event to Python with trigger()
"""
import bisect
import html
import json
from pathlib import Path
from urllib.parse import quote

import gradio as gr

from .theme import (ACCENT, EVENT_COLORS, LAYER_COLORS, OTHER_EVENT, OTHER_LAYER, OTHER_SECTION, OV_MARK_COLORS,
                    SECTION_COLORS)

LANE_ORDER = ["lead", "coro", "brass", "congas", "timbal", "bass", "piano", "piano2", "vibes", "other", "guitar", "maracas", "drums"]
MAX_LANES = 12        # local lanes plus kept cloud lanes (song #18 may reach 11)
LEAD_BARS = 1          # a moment's play button starts on the "1" this many 8-counts before the moment's own 8-count
WINDOW_BARS = 4        # bars of 8 counts on screen in the lanes
PLAYHEAD = 1 / 3       # where the fixed playhead sits, from the left
LABELS = {"break": "Rhythm break", "mambo": "Mambo starts", "coro": "Coro comes in", "hit": "Big hit"}
TAGS = {"break": "break", "mambo": "mambo", "coro": "coro in", "hit": "hit"}   # short names under the count pads


def _svg(body, size=18, extra=""):
    return f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" aria-hidden="true" {extra}>{body}</svg>'


def _stroke(d, width=2):
    return f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'


PLAY = _svg('<path d="M7 4l13 8-13 8z" fill="currentColor"/>')
PLAY_SMALL = _svg('<path d="M7 4l13 8-13 8z" fill="currentColor"/>', 12)
PAUSE = _svg('<path d="M6 4h4v16H6zM14 4h4v16h-4z" fill="currentColor"/>')
ICONS = {  # answer icons, kept from option B
    "break": _svg(_stroke("M8 5v14M16 5v14", 3), 14),
    "mambo": _svg(_stroke("M3 12h3l3-7 4 14 3-7h5", 2.2), 16),
    "coro": _svg('<circle cx="8" cy="9" r="3" fill="none" stroke="currentColor" stroke-width="2"/>'
                 '<circle cx="16" cy="9" r="3" fill="none" stroke="currentColor" stroke-width="2"/>'
                 + _stroke("M3 19c1-3 3-4 5-4s4 1 5 4M11 19c1-3 3-4 5-4s4 1 5 4"), 16),
    "hit": _svg(_stroke("M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8"), 16),
}


# ---------- small helpers ----------

def esc(text):
    # Song titles and notes go into HTML: escape them
    return html.escape(str(text))


def file_url(path):
    # Gradio serves a local file at this address when its folder is in launch(allowed_paths=[...])
    return f"/gradio_api/file={quote(str(Path(path).resolve()))}"


def clock(seconds):
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


def beat_at(m, t):
    # Index of the last beat at or before t
    return max(0, bisect.bisect_right(m["beats"], t) - 1)


def bar_count(m, t):
    # Bar number and count (1 to 8), counted from the first "1"; before the first "1" the bar is 0 or less
    i = bisect.bisect_right(m["beats"], t) - 1 - m["one_beat"]
    return i // 8 + 1, i % 8 + 1


def bar_starts(m):
    # Time of every count 1, from the first "1" on
    return m["beats"][m["one_beat"]::8]


def section_at(m, t):
    return next((s for s in m["sections"] if s["start"] <= t < s["end"]), m["sections"][-1])


def merged_sections(m):
    # Neighbouring sections with the same name become one block (seven montunos in a row are one montuno)
    out = []
    for s in m["sections"]:
        if out and out[-1]["name"] == s["name"]:
            out[-1] = dict(out[-1], end=s["end"])
        else:
            out.append(dict(s))
    return out


def event_color(kind):
    return EVENT_COLORS.get(kind, OTHER_EVENT)


def lanes_of(m):
    # Known lanes in a fixed order first, then any other layer; at most MAX_LANES
    names = [n for n in LANE_ORDER if n in m["layers"]] + [n for n in m["layers"] if n not in LANE_ORDER]
    return names[:MAX_LANES]


def _pct(m, t):
    return 100 * t / m["duration"]


# ---------- shared ----------

def chip(text, kind=""):
    # kind: "", "soft", "accent" or "ok"
    return f'<span class="eo-chip {kind}">{esc(text)}</span>'


def header_html(logo_url, title, right=""):
    img = f'<img src="{esc(logo_url)}" alt="El Oído logo">' if logo_url else ""
    return f'<div class="eo eo-header"><div class="eo-brand">{img}<span>{esc(title)}</span></div>{right}</div>'


# ---------- Song view ----------

def song_title_html(m):
    bpm = f"{m['bpm']:.0f} BPM" if m.get("bpm") else "BPM ?"
    one = chip('"1" confirmed', "ok") if m.get("one_confirmed") else chip('"1" unsure')
    return (f'<div class="eo eo-title"><div class="eo-row"><span class="eo-mono eo-muted" style="font-size:13px">'
            f'#{m["id"]:02d}</span><h1>{esc(m["title"])}</h1></div>'
            f'<div class="eo-muted" style="font-size:13px;margin-top:2px">{esc(m["artist"])} · {clock(m["duration"])}</div>'
            f'<div class="eo-chips">{chip(bpm)}{chip("On2", "accent")}{one}</div></div>')


def window_seconds(m):
    # How much music the lanes show at once: WINDOW_BARS bars of 8 counts at the song's median beat length
    gaps = sorted(b - a for a, b in zip(m["beats"], m["beats"][1:]))
    beat = gaps[len(gaps) // 2] if gaps else 0.33
    return min(m["duration"], WINDOW_BARS * 8 * beat)


def _shift(m, t):
    # How far the reel moves left (in % of its own width) so that time t sits under the playhead
    return (window_seconds(m) * PLAYHEAD - t) / m["duration"] * 100


LEVEL_MIN = 0.15      # an 8-count under this level (about 15 dB under the lane's own loud level) is drawn empty


def lane_blocks(m, name, color):
    # The bars of one lane. With m["levels"] (one 0..1 per 8-count, from the "1" on): one block per 8-count, darker
    # when the lane plays louder, so a lane that plays all song long still shows where it drops and where it pushes.
    # Without levels (an older map): the on/off spans as before.
    levels = (m.get("levels") or {}).get(name)
    if not levels:
        return "".join(f'<span style="left:{_pct(m, a):.3f}%;width:{_pct(m, b - a):.3f}%;background:{color}"></span>'
                       for a, b in m["layers"][name])
    starts = list(bar_starts(m)) + [m["duration"]]
    out = ""
    for i, lv in enumerate(levels[:len(starts) - 1]):
        if lv >= LEVEL_MIN:
            a, b = starts[i], starts[i + 1]
            out += (f'<span class="lv" style="left:{_pct(m, a):.3f}%;width:{_pct(m, b - a):.3f}%;background:{color};'
                     f'--lv:{0.25 + 0.75 * lv:.2f}"></span>')
    return out


def lanes_html(m, t=0.0, mixable=False):
    # The lanes flow right to left under a fixed playhead (a third from the left), about 4 bars on screen.
    # Section strip, event marks, faint lines on every "1" and the layer spans all sit on one reel that moves.
    # mixable: each lane in m["mix_lanes"] gets a mute switch (tap the name), every lane in m["layer_files"] an S (solo)
    segs = "".join(f'<div class="seg" style="left:{_pct(m, s["start"]):.3f}%;width:{_pct(m, s["end"] - s["start"]):.3f}%;'
                   f'background:{SECTION_COLORS.get(s["name"], OTHER_SECTION)}">{esc(s["name"])}</div>' for s in merged_sections(m))
    marks = "".join(f'<div class="mark" style="left:{_pct(m, e["time"]):.3f}%"></div>' for e in m["events"])
    ones = "".join(f'<i style="left:{_pct(m, b):.3f}%"></i>' for b in bar_starts(m))
    mix_lanes = m.get("mix_lanes", []) if mixable else []
    solo_lanes = m.get("layer_files", {}) if mixable else {}
    names, tracks = "", ""
    for name in lanes_of(m):
        color = LAYER_COLORS.get(name, OTHER_LAYER)
        spans = lane_blocks(m, name, color)
        label = f'<i style="background:{color}"></i>{esc(name)}'
        if name in mix_lanes:
            label = f'<button class="eo-name eo-mute" data-lane="{esc(name)}" aria-pressed="false" aria-label="Mute {esc(name)}">{label}</button>'
        else:
            label = f'<span class="eo-name">{label}</span>'
        if name in solo_lanes:
            label = f'<button class="eo-solo" data-solo="{esc(name)}" aria-pressed="false" aria-label="Solo {esc(name)}">S</button>' + label
        names += f'<div class="eo-lane-label" data-row="{esc(name)}">{label}</div>'
        tracks += f'<div class="eo-lane-row" data-row="{esc(name)}"><div class="eo-track">{spans}</div></div>'
    mode = " mix" if mixable else ""
    hint = '<div class="eo-hint">Solo: hear only that lane · Mute: take that lane out</div>' if mixable else ""
    heads = '<span class="eo-head-solo">Solo</span><span class="eo-head-mute">Mute</span>' if mixable else ""
    win = window_seconds(m)
    return (f'<div class="eo eo-card eo-lanes{mode}" data-dur="{m["duration"]}" data-win="{win:.3f}" data-head="{PLAYHEAD:.4f}"'
            f' data-song="{m["id"]}" data-mix="{esc(json.dumps(mix_lanes))}">'
            f'<div class="eo-lanes-grid"><div class="eo-names"><div class="eo-strip-gap">{heads}</div>{names}</div>'
            f'<div class="eo-view"><div class="eo-reel" style="width:{m["duration"] / win * 100:.2f}%;transform:translateX({_shift(m, t):.3f}%)">'
            f'<div class="eo-strip">{segs}{marks}</div><div class="eo-ones">{ones}</div>{tracks}</div>'
            f'<div class="eo-playhead" style="left:{PLAYHEAD * 100:.1f}%"></div></div></div>{hint}</div>')


def player_html(m, audio_url, t=0.0):
    # Play button, section slider (tap to jump), time, 0.75x speed and Loop 8 (repeats the current 8 counts).
    # t is where the song opens (play links use ?song=N&t=seconds)
    segs = "".join(f'<div style="flex:{s["end"] - s["start"]:.2f} 1 0;background:{SECTION_COLORS.get(s["name"], OTHER_SECTION)}"></div>'
                   for s in m["sections"])
    names = list(dict.fromkeys(s["name"] for s in m["sections"]))      # each section name once, in order
    legend = "".join(f'<span><i style="background:{SECTION_COLORS.get(n, OTHER_SECTION)}"></i>{esc(n.capitalize())}</span>'
                     for n in names)
    bars = json.dumps([round(b, 3) for b in bar_starts(m)])
    src = esc(audio_url)
    audio = f'<audio class="on" preload="metadata" src="{src}"></audio><audio class="spare" preload="none" src="{src}"></audio>' if audio_url else ""
    off = "" if audio_url else ' disabled title="No audio file for this song"'
    return (f'<div class="eo eo-player" data-dur="{m["duration"]}" data-t="{t:.2f}" data-bars="{esc(bars)}">{audio}'
            f'<div class="eo-player-row"><button class="eo-play" data-action="play" aria-label="Play or pause"{off}>'
            f'<span class="go">{PLAY}</span><span class="pause">{PAUSE}</span></button>'
            f'<div style="flex:1"><div class="eo-slider" data-action="seek"><div class="eo-slider-bar">{segs}</div>'
            f'<div class="eo-knob" style="left:{_pct(m, t):.2f}%"></div></div><div class="eo-legend">{legend}</div></div></div>'
            f'<div class="eo-controls"><span class="eo-time eo-mono"><b>{clock(t)}</b> <span class="eo-muted">/ {clock(m["duration"])}</span></span>'
            f'<span class="eo-mixing">mixing</span><span class="eo-mix-error">mix failed</span>'
            f'</div><div class="eo-controls"><button class="eo-btn" data-action="back" data-n="4" aria-label="Back four 8-counts">−4×8</button>'
            f'<button class="eo-btn" data-action="back" data-n="2" aria-label="Back two 8-counts">−2×8</button>'
            f'<span style="flex:1"></span><button class="eo-btn" data-action="speed" aria-pressed="false">0.75×</button>'
            f'<button class="eo-btn" data-action="loop" aria-pressed="false">Loop 8</button></div>'
            # the mini player: pinned to the bottom of the screen while the player above is scrolled out of view
            f'<div class="eo-mini"><button class="eo-play" data-action="play" aria-label="Play or pause"{off}>'
            f'<span class="go">{PLAY}</span><span class="pause">{PAUSE}</span></button>'
            f'<span class="eo-mini-time eo-mono"><b>{clock(t)}</b> <span class="eo-muted">/ {clock(m["duration"])}</span></span>'
            f'<span style="flex:1"></span><button class="eo-btn" data-action="back" data-n="2" aria-label="Back two 8-counts">−2×8</button>'
            f'</div></div>')


def _tags(m):
    # [bar, count, short name, background, text colour] for every event, used under the count pads
    out = []
    for e in m["events"]:
        bar, count = bar_count(m, e["time"])
        bg, fg = event_color(e["type"])
        out.append([bar, count, TAGS.get(e["type"], e["type"]), bg, fg])
    return out


def count_html(m, t=0.0):
    # Bar number, section, shift buttons, 8 count pads (2 and 6 ringed, the count playing now filled), event tags.
    # "Hide" folds the card to one line; the choice is remembered on that phone or laptop
    bar, count = bar_count(m, t)
    head = f"Bar {bar}" if bar >= 1 else "Before the 1"
    pads = ""
    for c in range(1, 9):
        cls = "now" if bar >= 1 and c == count else "on2" if c in (2, 6) else ""
        pads += f'<span class="{cls}">{c}</span>'
    tags = "".join(f'<span class="eo-tag" style="grid-column:{c}/span 2;background:{bg};color:{fg}">{esc(name)}</span>'
                   for b, c, name, bg, fg in _tags(m) if b == bar)
    grid = {"beats": m["beats"], "one": m["one_beat"], "tags": _tags(m),
            "sections": [[s["start"], s["name"]] for s in m["sections"]]}
    return (f'<div class="eo eo-card eo-count" data-grid="{esc(json.dumps(grid))}">'
            f'<div class="eo-count-head"><span class="eo-count-now"><b class="bar">{head}</b> · <span class="sec">{esc(section_at(m, t)["name"])}</span></span>'
            f'<span class="eo-count-off">Counts hidden</span>'
            f'<span style="display:flex;gap:6px"><button class="eo-btn" data-shift="-1" aria-label="Shift the 1 one beat earlier">−1</button>'
            f'<button class="eo-btn" data-shift="1" aria-label="Shift the 1 one beat later">+1</button>'
            f'<button class="eo-btn eo-fold" data-fold="counts" aria-expanded="true">Hide</button></span></div>'
            f'<div class="eo-count-body"><div class="eo-pads">{pads}</div><div class="eo-tags">{tags}</div></div></div>')


def lead_in(m, t):
    # Where a moment's play button starts: on the "1" of the 8-count before the moment's own 8-count,
    # so there are 8 to 15 counts to get ready (LEAD_BARS = 1)
    bar, _ = bar_count(m, t)
    i = m["one_beat"] + (bar - 1 - LEAD_BARS) * 8
    return m["beats"][i] if 0 <= i < len(m["beats"]) else 0.0


def moments_html(m):
    # One row per event; the play button starts on a "1", one 8-count or more before the moment (lead_in)
    rows = ""
    for e in m["events"]:
        bar, count = bar_count(m, e["time"])
        start = lead_in(m, e["time"])
        bg, fg = event_color(e["type"])
        detail = f' <span>· {esc(e["detail"])}</span>' if e.get("detail") else ""
        rows += (f'<div class="eo-moment"><span class="t eo-mono">{clock(e["time"])}</span>'
                 f'<span class="bc eo-mono">{bar} · {count}</span><span class="what">{esc(e["label"])}{detail}</span>'
                 f'<button data-t="{start:.2f}" aria-label="Play {esc(e["label"])}" style="background:{bg};color:{fg}">{PLAY_SMALL}</button></div>')
    return f'<div class="eo eo-card eo-moments">{rows}</div>'


# ---------- Practice: What comes next ----------

OV_MARKS = ("break", "coro", "mambo")   # moments drawn as marks in the song map; hits get their own faint row


def overview_html(m, t=0.0):
    # The whole song in one picture: sections with their first bar, the moments (break, coro, mambo), the big hits,
    # one thin row per layer, a time ruler and a playhead. Tap anywhere: it plays from the "1" of that 8-count.
    blocks = ""
    for s in merged_sections(m):
        w = _pct(m, s["end"] - s["start"])
        bar, _ = bar_count(m, s["start"] + 0.05)
        name = s["name"] if w >= 6 else s["name"][:1] if w >= 2.5 else ""     # a long name is clipped by the CSS
        blocks += (f'<div class="seg" style="left:{_pct(m, s["start"]):.3f}%;width:{w:.3f}%;'
                   f'background:{SECTION_COLORS.get(s["name"], OTHER_SECTION)}" title="{esc(s["name"])} · bar {bar} · {clock(s["start"])}">'
                   f'<b>{esc(name)}</b><span>{"b" + str(max(bar, 0)) if w >= 4 else ""}</span></div>')
    marks = "".join(f'<i style="left:{_pct(m, e["time"]):.3f}%;background:{OV_MARK_COLORS[e["type"]]}" '
                    f'title="{esc(e.get("label") or e["type"])} · {clock(e["time"])}"></i>'
                    for e in m["events"] if e["type"] in OV_MARKS)
    hits = "".join(f'<i style="left:{_pct(m, e["time"]):.3f}%"></i>' for e in m["events"] if e["type"] == "hit")
    # two columns: names on the left, tracks on the right (the playhead sits in the tracks column)
    names = ('<span class="eo-ov-name" style="height:32px">section</span>'
             '<span class="eo-ov-name" style="height:14px">moments</span><span class="eo-ov-name" style="height:8px">hits</span>')
    tracks = (f'<div class="eo-ov-track eo-ov-sec">{blocks}</div><div class="eo-ov-track eo-ov-ev">{marks}</div>'
              f'<div class="eo-ov-track eo-ov-hit">{hits}</div>')
    for name in lanes_of(m):
        color = LAYER_COLORS.get(name, OTHER_LAYER)
        spans = lane_blocks(m, name, color)
        names += f'<span class="eo-ov-name" style="height:10px"><i style="background:{color}"></i>{esc(name)}</span>'
        tracks += f'<div class="eo-ov-track eo-ov-lane">{spans}</div>'
    step = next(n for n in (30, 60, 120, 300) if m["duration"] / n <= 5)    # at most about 5 time labels
    ticks = "".join(f'<span style="left:{_pct(m, s):.3f}%">{clock(s)}</span>' for s in range(0, int(m["duration"]) - step // 3, step))
    tracks += f'<div class="eo-ov-ruler">{ticks}</div><div class="eo-ov-line" style="left:{_pct(m, t):.3f}%"></div>'
    legend = "".join(f'<span><i style="background:{OV_MARK_COLORS[k]}"></i>{LABELS[k]}</span>' for k in OV_MARKS)
    legend += f'<span><i style="background:{ACCENT};opacity:0.35;width:2px"></i>Big hits</span>'
    return (f'<div class="eo eo-card eo-ov" data-dur="{m["duration"]}" data-bars="{esc(json.dumps([round(b, 3) for b in bar_starts(m)]))}">'
            f'<div class="eo-ov-top"><b>Song map</b><span>tap a spot: it plays from that 8-count</span></div>'
            f'<div class="eo-ov-grid"><div class="eo-ov-names">{names}</div><div class="eo-ov-tracks">{tracks}</div></div>'
            f'<div class="eo-legend">{legend}</div></div>')


LYRIC_GRACE = 1.5      # seconds a sung line stays on screen after it ends


def lyric_at(lines, t):
    # (index of the line on screen or None, index of the next line or None) at time t
    i = bisect.bisect_right([ln["start"] for ln in lines], t) - 1
    now = i if i >= 0 and t <= lines[i]["end"] + LYRIC_GRACE else None
    nxt = i + 1 if i + 1 < len(lines) else None
    return now, nxt


LYRIC_BEFORE, LYRIC_AFTER = 1, 3     # lines on screen around the one sung now: more lines, more time to read


def lyric_line(ln, cls):
    # One lyric row: the English (bold) on top, the Spanish (grey) under it; with no English, the Spanish on top
    if ln is None:
        return f'<button class="eo-ly-line {cls} blank" data-t=""><b>&nbsp;</b><span>&nbsp;</span></button>'
    en, es = ln.get("en", "").strip(), ln["text"]
    return (f'<button class="eo-ly-line {cls}" data-t="{ln["start"]}"><b>{esc(en or es)}</b>'
            f'<span>{esc(es) if en else "&nbsp;"}</span></button>')


def lyrics_html(lyrics, t=0.0):
    # Lyrics card under the player: a short scroll of lines, the one sung now dark, the one before and the next ones
    # faded, so you can read ahead. English bold, Spanish grey under it. Tap a line: play from it.
    # lyrics is data/results/NN_lyrics.json ({"lines": [{"start", "end", "text", "en"}]}) or None.
    lines = (lyrics or {}).get("lines") or []
    if not lines:
        return ('<div class="eo eo-card eo-lyrics empty"><div class="eo-ly-head"><span>Lyrics</span></div>'
                '<div class="eo-ly-none eo-muted">No lyrics yet for this song.</div></div>')
    now, _ = lyric_at(lines, t)
    i = bisect.bisect_right([ln["start"] for ln in lines], t) - 1
    rows = ""
    for k in range(i - LYRIC_BEFORE, i + LYRIC_AFTER + 1):
        ln = lines[k] if 0 <= k < len(lines) else None
        rows += lyric_line(ln, "now" if k == now and k == i else "past" if k <= i else "next")
    data = json.dumps([[round(ln["start"], 2), round(ln["end"], 2), ln["text"], ln.get("en", "")] for ln in lines],
                      ensure_ascii=False)
    return (f'<div class="eo eo-card eo-lyrics" data-lines="{esc(data)}">'
            f'<div class="eo-ly-head"><span>Lyrics</span><span class="eo-chip soft">auto · may be wrong</span></div>'
            f'<div class="eo-ly-list">{rows}</div></div>')


def spot_html(label="Use current spot"):
    # A button for forms: it sends the player's time now to Python (evt.action == "spot", evt.t in seconds)
    return (f'<div class="eo eo-spot"><button class="eo-btn" data-action="spot">{esc(label)}</button>'
            f'<span class="eo-mono eo-muted">at <b>0:00</b></span></div>')


def practice_header_html(logo_url, done, total):
    right = f'<span class="eo-mono" style="font-size:13px;font-weight:600">{done:02d}/{total:02d}</span>'
    width = 100 * done / total if total else 0
    return header_html(logo_url, "Practice", right) + f'<div class="eo-progress"><div style="width:{width:.0f}%"></div></div>'


def stop_window(m, moment, hidden=2):
    # Beat indexes on screen: 6 beats before the stop, then the hidden beats between the stop and the moment
    stop = max(6, beat_at(m, moment["time"]) - hidden)
    return list(range(stop - 6, stop + hidden)), stop


def question_html(m, moment, text="See who is playing up to the stop, then pick what comes next."):
    bar, _ = bar_count(m, moment["time"])
    return (f'<div class="eo eo-card eo-question"><div class="eo-mono eo-muted" style="font-size:11px">'
            f'#{m["id"]:02d} · {esc(m["title"])} · bar {bar}</div><h1>What comes next?</h1><p>{esc(text)}</p></div>')


def stop_html(m, moment, hidden=2):
    # Who plays on each beat up to the stop; the hidden beats are hatched and shown as "?"
    idx, stop = stop_window(m, moment, hidden)
    beats = m["beats"]
    head = ""
    for j in idx:
        count = (j - m["one_beat"]) % 8 + 1
        hide = j >= stop
        head += f'<span class="{"q" if hide or count in (2, 6) else ""}">{"?" if hide else count}</span>'
    rows = ""
    for name in lanes_of(m):
        color = LAYER_COLORS.get(name, OTHER_LAYER)
        cells = ""
        for j in idx:
            a, b = beats[j], beats[j + 1] if j + 1 < len(beats) else m["duration"]
            lv, bi = (m.get("levels") or {}).get(name), (j - m["one_beat"]) // 8     # bar of this count
            on = (lv[bi] >= LEVEL_MIN if lv and 0 <= bi < len(lv)
                  else any(s < b and e > a for s, e in m["layers"][name]))
            cells += ('<span class="hidden"></span>' if j >= stop
                      else f'<span style="background:{color}"></span>' if on else "<span></span>")
        rows += f'<div class="eo-stop-row"><span class="name">{esc(name)}</span><div class="eo-cells">{cells}</div></div>'
    return (f'<div class="eo eo-card eo-stop"><div class="eo-stop-row eo-stop-head"><span class="name eo-muted">count</span>'
            f'<div class="eo-cells">{head}</div></div>{rows}</div>')


def practice_player_html(m, moment, audio_url, revealed=False, hidden=2):
    # "Play to the stop" plays the 6 beats before the stop; after an answer "Hear the moment" plays on past it
    idx, stop = stop_window(m, moment, hidden)
    beats = m["beats"]
    start, stop_t = beats[idx[0]], beats[stop]
    end = beats[min(len(beats) - 1, beat_at(m, moment["time"]) + 6)]
    label, action = ("Hear the moment", "reveal") if revealed else ("Play to the stop", "stop")
    audio = f'<audio preload="metadata" src="{esc(audio_url)}"></audio>' if audio_url else ""
    return (f'<div class="eo eo-practice" data-start="{start:.2f}" data-stop="{stop_t:.2f}" data-end="{end:.2f}">{audio}'
            f'<button class="eo-big" data-action="{action}">{PLAY}{label}</button></div>')


def score_html(streak, right, asked, weak_ids):
    weak = "".join(chip(f"{w:02d}") for w in weak_ids)
    return (f'<div class="eo eo-score"><span>streak <b>{streak}</b></span><span>score <b>{right}/{asked}</b></span>'
            f'<span style="flex:1"></span><span class="eo-muted">weak</span>{weak}</div>')


def answers_html(choices, picked=None, correct=None):
    # 2 x 2 answer buttons; after an answer the right one gets a green frame, a wrong pick a red one
    out = ""
    for c in choices:
        bg, fg = event_color(c)
        cls, mark = "", ""
        if picked is not None and c == correct:
            cls, mark = " right", "✓"
        elif picked is not None and c == picked:
            cls, mark = " wrong", "✗"
        out += (f'<button class="eo-answer{cls}" data-choice="{esc(c)}"><span class="icon" style="background:{bg};color:{fg}">'
                f'{ICONS.get(c, ICONS["hit"])}</span>{esc(LABELS.get(c, c))}<span class="mark">{mark}</span></button>')
    return f'<div class="eo eo-answers">{out}</div>'


# ---------- JavaScript (runs once per component; listeners sit on the component's root) ----------

PLAYER_JS = """
// Two audio players: "on" plays, "spare" loads the next mix so a mute or solo switches without a gap
const audio = () => element.querySelector('audio.on');
const spare = () => element.querySelector('audio.spare');
const box = () => element.querySelector('.eo-player');
let loop = null;                      // [start, end] of the 8 counts being repeated
let silent = false;                   // every lane muted
let opened = null;                    // the player box whose start time is already set
let job = 0;                          // only the newest mix switch counts
let unlocked = false;
const fmt = (s) => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
const bars = () => JSON.parse(box().dataset.bars);
function barIndex(t) {                // index of the 8-count playing at t (-1 before the first "1")
  const b = bars(); let i = b.length - 1; while (i >= 0 && b[i] > t) i--; return i;
}
function barAround(t) {
  const b = bars(), dur = parseFloat(box().dataset.dur), i = barIndex(t);
  return i < 0 ? [0, b[0] || dur] : [b[i], b[i + 1] || dur];
}
function unlock() {                   // iPhone: the spare player may only start later if it played once on a tap
  const s = spare(); if (unlocked || !s) return; unlocked = true;
  s.muted = true; s.play().then(() => { s.pause(); s.muted = false; }).catch(() => {});
}
function tick() {
  const a = audio(), b = box(); if (!a || !b) return;
  if (loop && a.currentTime >= loop[1]) a.currentTime = loop[0];
  const dur = a.duration || parseFloat(b.dataset.dur), t = a.currentTime;
  b.querySelector('.eo-knob').style.left = (100 * t / dur) + '%';
  b.querySelector('.eo-time b').textContent = fmt(t);
  const mini = b.querySelector('.eo-mini-time b'); if (mini) mini.textContent = fmt(t);
  b.classList.toggle('playing', !a.paused);
  window.dispatchEvent(new CustomEvent('eo-time', { detail: { t: t } }));
  if (!a.paused) requestAnimationFrame(tick);
}
function jump(t) {
  const a = audio(); a.currentTime = Math.max(0, t); if (loop) loop = barAround(a.currentTime); tick();
}
element.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-action]'), a = audio(); if (!btn || !a) return;
  const act = btn.dataset.action;
  unlock();
  if (act === 'play') { if (a.paused) a.play(); else a.pause(); }
  if (act === 'seek') {
    const r = btn.getBoundingClientRect();
    jump(Math.max(0, (e.clientX - r.left) / r.width) * (a.duration || parseFloat(box().dataset.dur)));
  }
  if (act === 'back') {                // back N 8-counts, landing on a "1"
    const i = barIndex(a.currentTime) - parseInt(btn.dataset.n, 10);
    jump(i < 0 ? 0 : bars()[i]);
  }
  if (act === 'speed' || act === 'loop') {
    const on = btn.getAttribute('aria-pressed') !== 'true';
    btn.setAttribute('aria-pressed', String(on));
    if (act === 'speed') { a.playbackRate = on ? 0.75 : 1; spare().playbackRate = a.playbackRate; }
    else loop = on ? barAround(a.currentTime) : null;
  }
});
element.addEventListener('loadedmetadata', (e) => {     // a new song opens at its t
  const a = audio(), b = box();
  if (e.target !== a || b === opened) return;
  opened = b; loop = null; a.currentTime = parseFloat(b.dataset.t) || 0;
}, true);
window.addEventListener('eo-mix', (e) => {
  if (!element.offsetParent) return;                         // a player in a hidden tab keeps its own song
  const a = audio(), s = spare(), b = box(); if (!a || !s || !b) return;
  b.classList.toggle('mixing', !!e.detail.pending);
  b.classList.toggle('mix-error', !!e.detail.error);
  if (e.detail.pending || e.detail.error) return;
  silent = !!e.detail.silent; a.muted = silent;          // every lane muted: time runs on, no sound
  if (silent) { job++; return; }                           // and drop any switch still on its way
  if (!e.detail.url) return;
  if (new URL(e.detail.url, location.href).href === a.src) return;   // already playing this mix
  const mine = ++job;
  s.src = e.detail.url; s.playbackRate = a.playbackRate; s.muted = false; s.load();
  s.addEventListener('canplay', function ready() {
    s.removeEventListener('canplay', ready);
    if (mine !== job) return;
    const target = a.currentTime + (a.paused ? 0 : 0.3);  // get ahead a little, then switch exactly there
    s.currentTime = target;
    s.addEventListener('seeked', function go() {
      s.removeEventListener('seeked', go);
      if (mine !== job) return;
      const flip = () => { a.classList.replace('on', 'spare'); s.classList.replace('spare', 'on'); s.muted = silent; };
      if (a.paused) { s.currentTime = a.currentTime; flip(); tick(); return; }
      const wait = () => {
        if (mine !== job) return;
        if (a.currentTime < target - 0.015 && !a.paused) { requestAnimationFrame(wait); return; }
        s.play().catch(() => {}); a.pause(); flip(); tick();
      };
      wait();
    });
  });
});
['play', 'pause', 'seeked'].forEach((n) => element.addEventListener(n, (e) => { if (e.target === audio()) tick(); }, true));
// The mini player shows while the play row is scrolled out of view (only for the player in the open tab)
const inView = new IntersectionObserver((seen) => {   // not called "watch": Gradio passes a watch argument
  const b = box(); if (!b) return;
  seen.forEach((s) => b.classList.toggle('away', !s.isIntersecting && !!element.offsetParent));
});
let watched = null;
function follow() {                   // a new song replaces the player's HTML: watch the new play row
  const row = element.querySelector('.eo-player-row');
  if (!row || row === watched) return;
  if (watched) inView.unobserve(watched);
  watched = row; inView.observe(row);
}
follow(); new MutationObserver(follow).observe(element, { childList: true, subtree: true });
window.addEventListener('eo-seek', (e) => {
  const a = audio(); if (!a || !element.offsetParent) return;      // a player in a hidden tab stays still
  unlock(); jump(e.detail.t); a.play();
});
"""

LANES_JS = """
const off = new Set(), solo = new Set();
let ticket = 0;
element.addEventListener('click', async (e) => {
  const name = e.target.closest('[data-lane]'), s = e.target.closest('[data-solo]');
  if ((!name && !s) || !server.mix_layers) return;
  if (name) { const l = name.dataset.lane; if (off.has(l)) off.delete(l); else off.add(l); }
  if (s) { const l = s.dataset.solo; if (solo.has(l)) solo.delete(l); else solo.add(l); }
  const box = element.querySelector('.eo-lanes'), all = JSON.parse(box.dataset.mix);
  const audible = solo.size ? [...solo] : all.filter((l) => !off.has(l));    // solo wins over mute
  element.querySelectorAll('[data-row]').forEach((r) => {           // the name and the lane of each row
    const l = r.dataset.row;
    r.classList.toggle('off', !audible.includes(l));
    const sb = r.querySelector('[data-solo]'), nb = r.querySelector('[data-lane]');
    if (sb) sb.setAttribute('aria-pressed', String(solo.has(l)));
    if (nb) nb.setAttribute('aria-pressed', String(off.has(l)));          // pressed = muted
  });
  const mine = ++ticket;                                   // only the last tap counts
  if (!audible.length) { window.dispatchEvent(new CustomEvent('eo-mix', { detail: { silent: true } })); return; }
  window.dispatchEvent(new CustomEvent('eo-mix', { detail: { pending: true } }));
  try {
    const url = await server.mix_layers({ song: parseInt(box.dataset.song, 10), lanes: audible });   // one argument
    if (mine === ticket) window.dispatchEvent(new CustomEvent('eo-mix', { detail: { url: url } }));
  } catch (err) {
    console.error('mix_layers failed', err);
    if (mine === ticket) window.dispatchEvent(new CustomEvent('eo-mix', { detail: { error: true } }));
  }
});
window.addEventListener('eo-time', (e) => {                  // move the reel so the time playing sits under the playhead
  const box = element.querySelector('.eo-lanes'), reel = element.querySelector('.eo-reel'); if (!box || !reel) return;
  const d = box.dataset, shift = (parseFloat(d.win) * parseFloat(d.head) - e.detail.t) / parseFloat(d.dur) * 100;
  reel.style.transform = 'translateX(' + shift + '%)';
});
"""

COUNT_JS = """
let card = null, g = null, last = '';
function fold(hide) {                 // fold the card to one line, or open it again
  const c = element.querySelector('.eo-count'), b = element.querySelector('[data-fold]'); if (!c || !b) return;
  c.classList.toggle('folded', hide); b.textContent = hide ? 'Show' : 'Hide'; b.setAttribute('aria-expanded', String(!hide));
}
function saved() { try { return localStorage.getItem('eo-counts') === 'hidden'; } catch (err) { return false; } }
fold(saved());
element.addEventListener('click', (e) => {
  const b = e.target.closest('[data-shift]');
  if (b) trigger('click', { action: 'shift', delta: parseInt(b.dataset.shift, 10) });
  if (e.target.closest('[data-fold]')) {
    const hide = !element.querySelector('.eo-count').classList.contains('folded');
    fold(hide);
    try { localStorage.setItem('eo-counts', hide ? 'hidden' : 'shown'); } catch (err) { /* not saved: fine */ }
  }
});
window.addEventListener('eo-time', (e) => {
  const c = element.querySelector('.eo-count'); if (!c) return;
  if (c !== card) { card = c; g = JSON.parse(c.dataset.grid); last = ''; fold(saved()); }   // a new song keeps the choice
  const t = e.detail.t;
  let lo = 0, hi = g.beats.length - 1;                 // last beat at or before t (-1 before the first beat)
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (g.beats[mid] <= t) lo = mid; else hi = mid - 1; }
  if (t < g.beats[0]) lo = -1;
  const k = lo - g.one, bar = Math.floor(k / 8) + 1, count = ((k % 8) + 8) % 8 + 1;
  if (bar + ':' + count === last) return;
  last = bar + ':' + count;
  let sec = g.sections[0][1];
  g.sections.forEach((s) => { if (s[0] <= t) sec = s[1]; });
  c.querySelector('.bar').textContent = bar >= 1 ? 'Bar ' + bar : 'Before the 1';
  c.querySelector('.sec').textContent = sec;
  c.querySelectorAll('.eo-pads span').forEach((p, i) => {
    const n = i + 1;
    p.className = (bar >= 1 && n === count) ? 'now' : (n === 2 || n === 6) ? 'on2' : '';
  });
  c.querySelector('.eo-tags').innerHTML = g.tags.filter((x) => x[0] === bar).map((x) =>
    '<span class="eo-tag" style="grid-column:' + x[1] + '/span 2;background:' + x[3] + ';color:' + x[4] + '">' + x[2] + '</span>').join('');
});
"""

MOMENTS_JS = """
element.addEventListener('click', (e) => {
  const b = e.target.closest('[data-t]');
  if (b) window.dispatchEvent(new CustomEvent('eo-seek', { detail: { t: parseFloat(b.dataset.t) } }));
});
"""

OVERVIEW_JS = """
const box = () => element.querySelector('.eo-ov');
element.addEventListener('click', (e) => {          // tap: play from the "1" of the 8-count at that spot
  const tr = e.target.closest('.eo-ov-track, .eo-ov-ruler'), b = box(); if (!tr || !b) return;
  const r = tr.getBoundingClientRect(), x = Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1);
  const t = x * parseFloat(b.dataset.dur), bars = JSON.parse(b.dataset.bars);
  let i = bars.length - 1; while (i >= 0 && bars[i] > t) i--;
  window.dispatchEvent(new CustomEvent('eo-seek', { detail: { t: i < 0 ? 0 : bars[i] } }));
});
window.addEventListener('eo-time', (e) => {          // the playhead follows the music
  const b = box(), h = element.querySelector('.eo-ov-line'); if (!b || !h || !element.offsetParent) return;
  h.style.left = (100 * e.detail.t / parseFloat(b.dataset.dur)) + '%';
});
"""

LYRICS_JS = """
let key = null, lines = [], shown = '';
function load() {                                    // read the lines again when the song changes
  const b = element.querySelector('.eo-lyrics'); const d = b ? b.dataset.lines : null;
  if (d !== key) { key = d; lines = d ? JSON.parse(d) : []; shown = ''; }
  return b;
}
const esc = (x) => String(x).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
function row(k, cls) {                               // same row as lyric_line in Python
  const ln = lines[k];
  if (!ln) return '<button class="eo-ly-line ' + cls + ' blank" data-t=""><b>&nbsp;</b><span>&nbsp;</span></button>';
  const en = (ln[3] || '').trim();
  return '<button class="eo-ly-line ' + cls + '" data-t="' + ln[0] + '"><b>' + esc(en || ln[2]) + '</b><span>' +
         (en ? esc(ln[2]) : '&nbsp;') + '</span></button>';
}
function show(t) {
  const b = load(); if (!b || !lines.length) return;
  let i = lines.length - 1; while (i >= 0 && lines[i][0] > t) i--;
  const now = i >= 0 && t <= lines[i][1] + 1.5 ? i : -1;
  if (i + '|' + now === shown) return;                 // same lines as before: leave them
  const moved = shown !== '' && shown.split('|')[0] !== String(i);
  shown = i + '|' + now;
  let html = '';
  for (let k = i - 1; k <= i + 3; k++) html += row(k, k === now ? 'now' : k <= i ? 'past' : 'next');
  const list = b.querySelector('.eo-ly-list'); list.innerHTML = html;
  if (moved) { list.classList.remove('fresh'); void list.offsetWidth; list.classList.add('fresh'); }   // soft slide up
}
window.addEventListener('eo-time', (e) => { if (element.offsetParent) show(e.detail.t); });   // a hidden tab stays still
element.addEventListener('click', (e) => {          // tap a line: play from just before it
  const b = e.target.closest('[data-t]'); if (!b || b.dataset.t === '') return;
  window.dispatchEvent(new CustomEvent('eo-seek', { detail: { t: Math.max(0, parseFloat(b.dataset.t) - 0.3) } }));
});
"""

PRACTICE_JS = """
let until = null;
function watch() {
  const a = element.querySelector('audio'); if (!a || until === null) return;
  if (a.currentTime >= until) { a.pause(); until = null; return; }
  requestAnimationFrame(watch);
}
element.addEventListener('click', (e) => {
  const b = e.target.closest('[data-action]'), a = element.querySelector('audio'); if (!b || !a) return;
  const d = element.querySelector('.eo-practice').dataset, reveal = b.dataset.action === 'reveal';
  a.currentTime = parseFloat(reveal ? d.stop : d.start);
  until = parseFloat(reveal ? d.end : d.stop);
  a.play(); requestAnimationFrame(watch);
});
"""

ANSWERS_JS = """
element.addEventListener('click', (e) => {
  const b = e.target.closest('[data-choice]');
  if (b) trigger('click', { action: 'answer', choice: b.dataset.choice });
});
"""


# ---------- gr.HTML wrappers ----------

def _block(value, js=None, server_functions=None):
    return gr.HTML(value, js_on_load=js, apply_default_css=False, container=False, padding=False,
                   server_functions=server_functions)


def make_static(value):
    # Header, title, question card, score row: no clicks
    return _block(value)


def make_lanes(m, t=0.0, mix_layers=None):
    # mix_layers(req) gets {"song": id, "lanes": [...]} and returns the address of the audio to play (see mixer.py).
    # Without it the lanes are a picture only. The function must be named mix_layers: the browser calls it by that name.
    # Gradio passes server functions one argument, so song and lanes come together in one dict.
    if mix_layers is None:
        return _block(lanes_html(m, t), LANES_JS)
    return _block(lanes_html(m, t, mixable=True), LANES_JS, [mix_layers])


def make_player(m, audio_url, t=0.0):
    return _block(player_html(m, audio_url, t), PLAYER_JS)


SPOT_JS = """
let last = 0;
window.addEventListener('eo-time', (e) => {          // keep the time of the player in the open tab
  if (!element.offsetParent) return;
  last = e.detail.t; const b = element.querySelector('.eo-spot b');
  if (b) b.textContent = Math.floor(last / 60) + ':' + String(Math.floor(last % 60)).padStart(2, '0');
});
element.addEventListener('click', (e) => {
  if (e.target.closest('[data-action="spot"]')) trigger('click', { action: 'spot', t: last });
});
"""


def make_spot(label="Use current spot"):
    # .click(fn) receives gr.EventData with evt.action == "spot" and evt.t (seconds); ui.bar_count(m, t) gives bar, count
    return _block(spot_html(label), SPOT_JS)


def make_count(m, t=0.0):
    # .click(fn) receives gr.EventData with evt.action == "shift" and evt.delta (-1 or 1)
    return _block(count_html(m, t), COUNT_JS)


def make_moments(m):
    return _block(moments_html(m), MOMENTS_JS)


def make_overview(m, t=0.0):
    # The song map picture; taps send eo-seek to the player on the same tab
    return _block(overview_html(m, t), OVERVIEW_JS)


def make_lyrics(lyrics, t=0.0):
    # Lyrics card under the player; follows eo-time, a tap sends eo-seek
    return _block(lyrics_html(lyrics, t), LYRICS_JS)


def make_stop(m, moment):
    return _block(stop_html(m, moment))


def make_practice_player(m, moment, audio_url, revealed=False):
    return _block(practice_player_html(m, moment, audio_url, revealed), PRACTICE_JS)


def make_answers(choices, picked=None, correct=None):
    # .click(fn) receives gr.EventData with evt.action == "answer" and evt.choice
    return _block(answers_html(choices, picked, correct), ANSWERS_JS)
