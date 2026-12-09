"""EO-11 practice app, 4 tabs: Song, Draw, Quiz (Which song, What comes next, Cards, weak songs) and Tap "1".

Run from the repo root:  caffeinate -i .venv/bin/python practice/app.py   (caffeinate keeps the Mac awake)
Laptop: http://localhost:7860 · phone on the home Wi-Fi: APP_BASE_URL · login with APP_PASSWORD (any user name).
APP_SHARE=true also opens a Gradio share link (D21); it changes at every start. Settings come from .env.
The look comes from practice/ui (README.md there); the questions and the practice log live in drills.py.
"""
import csv
import os
import random
import socket
import sys
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import gradio as gr
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))              # so "ui" and "drills" import from practice/
import beats as bt
import drills as dr
import tap_one as tap                      # EO-05 tap page: its functions are reused here
from ui import components as ui, mixer, theme

load_dotenv(ROOT / ".env")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
APP_SHARE = os.getenv("APP_SHARE", "false").strip().lower() == "true"
APP_BASE_URL = os.getenv("APP_BASE_URL", "").strip()
LOGO = ui.file_url(ROOT / "brand" / "logo.png")
CHOICES = ["break", "mambo", "coro", "hit"]
NONE_YET = '<p class="eo eo-muted">none yet</p>'
MODES = ["Which song", "What comes next", "Cards"]   # the Quiz tab's mode picker
REBUILDS = {}                              # song id -> last answer from n8n after a shift


# ---------- Song view ----------

def mix_layers(req):
    # Called by the lanes (Solo and Mute) with {"song": id, "lanes": [...]}; returns the address of the audio to play
    song = dr.load_map(req["song"])
    path = mixer.make_mix(ROOT, song, req["lanes"])
    return ui.file_url(path) if path else dr.audio_url(song["id"])


def event_list(m, events):
    # A moments list (play buttons start one 8-count early, lead_in) or "none yet"
    return ui.moments_html(dict(m, events=events)) if events else NONE_YET


def map_text(song_id):
    # The text count map (NN_map.md) for the closed "Count map (text)" fold
    return f"```\n{(dr.RESULTS / f'{song_id:02d}_map.md').read_text(encoding='utf-8')}\n```"


def song_view(song_id, t=0.0):
    # Everything Song view shows for one song, opened at t seconds
    m = dr.load_map(song_id)
    t = min(max(float(t), 0.0), m["duration"])
    p = dr.load_patterns()
    chip = ui.chip("check layers", "soft") if dr.check_layers(m) else ""
    return [song_id, song_id, ui.header_html(LOGO, "El Oído", chip) + ui.song_title_html(m), ui.lanes_html(m, t, mixable=True),
            ui.player_html(m, dr.audio_url(song_id), t), ui.overview_html(m, t), ui.count_html(m, t),
            ui.moments_html(dict(m, events=dr.moment_events(m))), event_list(m, dr.standout_events(song_id, p)),
            event_list(m, dr.choreo_events(m, p)), f"Similar songs: {dr.similar_text(song_id, p)}",
            REBUILDS.get(song_id, ""), map_text(song_id)]


def link_target(params, ids):
    # Airtable play link ?song=N&t=seconds -> (N, t); no link or an unknown song opens the first song at 0
    try:
        song, t = int(params.get("song", "")), float(params.get("t", 0) or 0)
    except ValueError:
        return ids[0], 0.0
    return (song, t) if song in ids else (ids[0], 0.0)


def on_load(request: gr.Request):
    # Runs when the page opens (after the login page too: the browser keeps ?song=N&t=seconds in its address)
    return song_view(*link_target(dict(request.query_params), dr.map_ids()))


def n8n_up(url):
    # True when n8n's host and port answer (a 2 s try; no request is sent)
    u = urlparse(url)
    try:
        socket.create_connection((u.hostname, u.port or 80), timeout=2).close()
        return True
    except OSError:
        return False


def rebuild(song_id, post, url):
    # Background thread: n8n answers only when events, sections and the map are rebuilt
    try:
        r = post(url, {"id": song_id, "from_step": "events"})
        status = getattr(r, "status_code", 200)
        try:
            reply = r.json().get("status", "unknown")
        except Exception:
            reply = "unknown"
        REBUILDS[song_id] = f"Last rebuild in n8n: {reply}." if status < 400 else f"n8n answered with error {status}."
    except Exception:
        REBUILDS[song_id] = "n8n did not answer: the fix is saved, start the rebuild in n8n."
    print(f"song {song_id}: {REBUILDS[song_id]}")


def save_shift(song_id, delta, post=tap.real_post, fixes_csv=None, rerun=tap.rerun_beats, url=None, up=n8n_up):
    # 1. save the shift in one_fixes.csv, 2. re-run beats.py, 3. n8n rebuilds from events on, in the background.
    # The shift stays saved whatever happens after 1.
    url = tap.N8N_WEBHOOK_URL if url is None else url
    fixes_csv = Path(fixes_csv or bt.FIXES_CSV)
    new = not fixes_csv.exists()
    with open(fixes_csv, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(tap.FIXES_HEADER)
        w.writerow([song_id, "shift", f"{delta:+d}", datetime.now().isoformat(timespec="seconds")])
    lines = [f'Saved: the "1" of #{song_id:02d} moves {delta:+d} beat.']
    ok, out = rerun(song_id)
    lines.append("Beats updated." if ok else f"beats.py failed: {' '.join(out)}")
    if not url:
        lines.append("N8N_WEBHOOK_URL is not set in .env: run events, sections and the map yourself.")
    elif not up(url):
        lines.append("n8n is not reachable (is it running?): start the rebuild from events when n8n runs.")
    else:
        threading.Thread(target=rebuild, args=(song_id, post, url), daemon=True).start()
        lines.append("Rebuilding in n8n, reopen the song in a minute.")
    return "\n\n".join(lines)


def on_shift(song_id, evt: gr.EventData):
    # The count card's -1 and +1 buttons
    data = getattr(evt, "_data", None) or {}
    if data.get("action") != "shift":
        return gr.update()
    return save_shift(song_id, int(data["delta"]))


def save_tap_rows(song_id, taps, post=tap.real_post, fixes_csv=None, rerun=tap.rerun_beats, url=None, up=n8n_up):
    # Tap tab: tap_one.save_taps saves the taps and re-runs beats.py; n8n then rebuilds in the background (as the shift)
    url = tap.N8N_WEBHOOK_URL if url is None else url
    saved = tap.save_taps(song_id, taps, post, fixes_csv=fixes_csv or bt.FIXES_CSV, rerun=rerun, url="")
    if not url:
        return saved                                  # its last line already says the webhook URL is not set
    lines = saved.split("\n\n")[:-1]                  # drop that "not set" line: n8n is called below
    if not up(url):
        lines.append("n8n is not reachable (is it running?): the taps are saved, start the rebuild from events when n8n runs.")
    else:
        threading.Thread(target=rebuild, args=(song_id, post, url), daemon=True).start()
        lines.append("Rebuilding in n8n, reopen the song in a minute.")
    return "\n\n".join(lines)


# ---------- Quiz tab ----------

def scored(score, right):
    return {"asked": score["asked"] + 1, "right": score["right"] + right, "streak": score["streak"] + 1 if right else 0}


def score_row(score):
    return ui.score_html(score["streak"], score["right"], score["asked"], dr.weakest(3))


def name_view(q):
    # Which song: the clip, the 4 titles (an update of the one radio, never a new radio), no result yet
    return dr.clip_html(dr.audio_url(q["song"]), q["start"], q["end"]), gr.update(choices=q["choices"], value=None), ""


def on_name(pick, q, score):
    if q["answered"] or not pick:
        return gr.update(), q, score, gr.update()
    right = pick == q["answer"]
    dr.log_answer("name", q["song"], "name that song", pick, right)
    score = scored(score, right)
    text = "Right!" if right else f"No: it was {q['answer']}."
    return f"{text} (#{q['song']:02d}, from {ui.clock(q['start'])})", dict(q, answered=True), score, score_row(score)


def moment_of(q):
    return {"time": q["time"], "type": q["type"]}


def next_view(q, score):
    # What comes next: header, question, who plays up to the stop, the player and the 4 answers
    m = dr.load_map(q["song"])
    return (ui.practice_header_html(LOGO, score["asked"] % 10, 10), ui.question_html(m, moment_of(q)),
            ui.stop_html(m, moment_of(q), dr.HIDDEN), ui.practice_player_html(m, moment_of(q), dr.audio_url(q["song"])),
            ui.answers_html(CHOICES))


def on_next_answer(q, score, evt: gr.EventData):
    # An answer button: mark right and wrong, log it, and turn the player into "Hear the moment"
    pick = (getattr(evt, "_data", None) or {}).get("choice")
    if q["answered"] or pick not in CHOICES:
        return gr.update(), gr.update(), q, score, gr.update()
    right = pick == q["type"]
    dr.log_answer("next", q["song"], f"what comes next at {q['time']}", pick, right)
    score = scored(score, right)
    m = dr.load_map(q["song"])
    return (ui.answers_html(CHOICES, pick, q["type"]),
            ui.practice_player_html(m, moment_of(q), dr.audio_url(q["song"]), revealed=True),
            dict(q, answered=True), score, score_row(score))


def flash_view(c):
    # The question only; the answer and its play button come with "Show answer"
    return f"### {c['q']}", "", ""


def on_show(c):
    return f"**{c['a']}**", dr.clip_html(dr.audio_url(c["song"]), c["t"])


def new_name():
    q = dr.name_question()
    return (q, *name_view(q))


def new_next(score):
    q = dr.next_question()
    return (q, *next_view(q, score))


def on_grade(right, c, score):
    # "I knew it" or "I missed it": log it, then the next card
    dr.log_answer("flash", c["song"], c["q"], "knew" if right else "missed", right)
    score = scored(score, right)
    c = dr.flash_question()
    return (c, score, score_row(score), *flash_view(c))


def on_mode(mode):
    # The mode picker shows one of the three quiz groups
    return [gr.update(visible=mode == k) for k in MODES]


# ---------- Draw ----------

def on_draw():
    # A random song with audio, from the start, in a plain player; nothing of the map shows (no title, song map or text)
    song = random.choice(sorted(dr.audio_files()))
    return (song, dr.clip_html(dr.audio_url(song), 0), "Song drawn. Listen, count, then reveal the map.", "", "", "",
            gr.update(visible=False))


def on_reveal(song):
    # (note, player, title, song map, text map, fold). After Reveal the El Oído player replaces the plain one, so a tap
    # on the song map plays from that 8-count (press play again)
    if song is None:
        return "Draw a song first.", gr.update(), "", "", "", gr.update(visible=False)
    if song not in dr.map_ids():
        return (f"#{song:02d} {dr.song_names().get(song, '')}: no map yet (run the pipeline for this song).", gr.update(),
                "", "", "", gr.update(visible=False))
    m = dr.load_map(song)
    return ("Map revealed: press play again, or tap the song map to play from that 8-count.",
            ui.player_html(m, dr.audio_url(song), 0.0), ui.song_title_html(m), ui.overview_html(m, 0.0), map_text(song),
            gr.update(visible=True))


# ---------- The page ----------

def build_demo():
    ids = dr.map_ids()
    names = dr.song_names()
    first = dr.load_map(ids[0])
    zero = {"asked": 0, "right": 0, "streak": 0}
    nq, fq, cq = dr.name_question(), dr.next_question(), dr.flash_question()
    with gr.Blocks(title="El Oído") as demo:
        with gr.Tabs():
            # Song is the first tab, so a play link (?song=N&t=seconds) lands here: a player in a hidden tab ignores eo-seek
            with gr.Tab("Song"):
                current = gr.State(ids[0])
                head = ui.make_static(ui.header_html(LOGO, "El Oído") + ui.song_title_html(first))
                picker = gr.Dropdown(choices=[(f"#{i:02d} {names.get(i, '')}", i) for i in ids], value=ids[0],
                                     label="Song", container=False)
                lanes = ui.make_lanes(first, 0.0, mix_layers=mix_layers)
                player = ui.make_player(first, dr.audio_url(ids[0]), 0.0)
                overview = ui.make_overview(first, 0.0)
                count = ui.make_count(first, 0.0)
                shift_note = gr.Markdown()
                moments = ui.make_moments(dict(first, events=dr.moment_events(first)))
                gr.Markdown("**Standouts** (patterns.json; rare = guess)")
                standouts = ui.make_moments(dict(first, events=[]))     # filled when the page opens (on_load)
                gr.Markdown("**Choreo notes**")
                choreo = ui.make_moments(dict(first, events=[]))
                similar = gr.Markdown()
                with gr.Accordion("Count map (text)", open=False):
                    the_text = gr.Markdown(map_text(ids[0]))
                view = [current, picker, head, lanes, player, overview, count, moments, standouts, choreo, similar,
                        shift_note, the_text]
                picker.input(song_view, picker, view)
                count.click(on_shift, current, shift_note)
                demo.load(on_load, None, view)

            with gr.Tab("Draw"):
                drawn = gr.State(None)
                draw = gr.Button("Draw a song", variant="primary")
                dplayer = ui.make_player(first, "", 0.0)
                dplayer.value = ""                           # empty until a draw: nothing of any map on the page
                note = gr.Markdown()
                reveal = gr.Button("Reveal the map")
                dtitle = ui.make_static("")
                dmap = ui.make_overview(first, 0.0)
                dmap.value = ""                              # the song map shows only after Reveal
                with gr.Accordion("Count map (text)", open=False, visible=False) as dfold:
                    dtext = gr.Markdown()
                draw.click(on_draw, None, [drawn, dplayer, note, dtitle, dmap, dtext, dfold])
                reveal.click(on_reveal, drawn, [note, dplayer, dtitle, dmap, dtext, dfold])

            with gr.Tab("Quiz") as quiz_tab:
                score = gr.State(zero)                       # one score for the three modes
                mode = gr.Radio(MODES, value=MODES[0], label="Quiz mode")
                with gr.Column(visible=True) as which:
                    nstate = gr.State(nq)
                    nclip = gr.HTML(name_view(nq)[0])
                    npick = gr.Radio(choices=nq["choices"], label="Which song is it?")
                    nresult = gr.Markdown()
                    nnext = gr.Button("Next song", variant="primary")
                with gr.Column(visible=False) as comes_next:
                    xstate = gr.State(fq)
                    fm = dr.load_map(fq["song"])
                    xhead = ui.make_static(ui.practice_header_html(LOGO, 0, 10))
                    xq = ui.make_static(ui.question_html(fm, moment_of(fq)))
                    xstop = ui.make_stop(fm, moment_of(fq))
                    xplayer = ui.make_practice_player(fm, moment_of(fq), dr.audio_url(fq["song"]))
                    answers = ui.make_answers(CHOICES)
                    xnext = gr.Button("Next moment", variant="primary")
                with gr.Column(visible=False) as cards:
                    cstate = gr.State(cq)
                    cquestion = gr.Markdown(flash_view(cq)[0])
                    show = gr.Button("Show answer")
                    canswer, cclip = gr.Markdown(), gr.HTML()
                    with gr.Row():
                        knew, missed = gr.Button("I knew it", variant="primary"), gr.Button("I missed it")
                score_box = ui.make_static(score_row(zero))
                gr.Markdown("**The 10 weakest songs** (share of missed answers in practice_log.csv)")
                weak = gr.Markdown(dr.weak_md())
                mode.change(on_mode, mode, [which, comes_next, cards])
                npick.input(on_name, [npick, nstate, score], [nresult, nstate, score, score_box]).then(dr.weak_md, None, weak)
                nnext.click(new_name, None, [nstate, nclip, npick, nresult])
                answers.click(on_next_answer, [xstate, score], [answers, xplayer, xstate, score, score_box]).then(
                    dr.weak_md, None, weak)
                xnext.click(new_next, score, [xstate, xhead, xq, xstop, xplayer, answers])
                show.click(on_show, cstate, [canswer, cclip])
                for btn, right in [(knew, True), (missed, False)]:
                    btn.click(lambda c, s, r=right: on_grade(r, c, s), [cstate, score],
                              [cstate, score, score_box, cquestion, canswer, cclip]).then(dr.weak_md, None, weak)
                quiz_tab.select(dr.weak_md, None, weak)

            with gr.Tab('Tap "1"'):
                songs = tap.song_list()
                tsong = gr.Dropdown(choices=songs, value=songs[0][1], label="Song (unsure songs first)")
                tinfo = gr.Markdown(tap.info_md(songs[0][1]))
                tbar = gr.Number(value=1, minimum=1, precision=0, label="Play from 8-count")
                tplayer = gr.HTML(tap.player_html(songs[0][1], 1))
                gr.Markdown('Press play, then press TAP on every "1" for a few 8-counts.')
                tap_btn = gr.Button("TAP", variant="primary", size="lg", elem_id="eo-tap-btn")
                taps = gr.Textbox(label="Taps (seconds)", value="")
                tstatus = gr.Markdown()
                with gr.Row():
                    clear, save = gr.Button("Clear taps"), gr.Button("Save", variant="primary")

                def on_tap_save(song_id, text):
                    t = tap.parse_taps(text)
                    ok, message = tap.check_taps(t, tap.load_beats(song_id)["beats"])
                    return (save_tap_rows(song_id, t), "") if ok else (message, text)

                tsong.change(lambda s: (tap.info_md(s), tap.player_html(s, 1), 1, "", ""), tsong,
                             [tinfo, tplayer, tbar, taps, tstatus])
                tbar.change(lambda s, n: tap.player_html(s, n), [tsong, tbar], tplayer)
                tap_btn.click(lambda text, s: (text, tap.check_taps(tap.parse_taps(text), tap.load_beats(s)["beats"])[1]),
                              [taps, tsong], [taps, tstatus], js=tap.TAP_JS)
                clear.click(lambda: ("", ""), None, [taps, tstatus])
                save.click(on_tap_save, [tsong, taps], [tstatus, taps])
    return demo


# ---------- Start ----------

def launch_settings(password, share, base_url=APP_BASE_URL):
    # (launch kwargs, message). The port comes from APP_BASE_URL (7860 when it has none).
    # A share link only with a password: anyone with the link could open the app.
    kwargs = dict(**theme.LAUNCH, server_name="0.0.0.0", server_port=urlparse(base_url).port or 7860,
                  allowed_paths=["audio", "brand", "stems"], favicon_path="brand/favicon.png",
                  auth=lambda u, p: p == password, share=bool(share and password))
    if not password:
        message = "APP_PASSWORD is empty in .env: the app does not start (anyone on the Wi-Fi could open it)."
        if share:
            message += " APP_SHARE=true: no share link without a password either."
    elif share:
        message = "APP_SHARE=true: a Gradio share link opens too; it changes at every start, copy it to your phone."
    else:
        message = "APP_SHARE=false: home Wi-Fi only, no share link."
    return kwargs, message


def main():
    kwargs, message = launch_settings(APP_PASSWORD, APP_SHARE)
    print(message)
    if not APP_PASSWORD:
        sys.exit(1)
    if not dr.quiz_ids():
        print("No song has both a map and an audio file yet: run the pipeline (EO-04 to EO-08) first.")
        sys.exit(1)
    os.chdir(ROOT)                       # allowed_paths and the favicon are relative to the repo root
    demo = build_demo()
    _, _, share_url = demo.launch(**kwargs, prevent_thread_lock=True)
    print(f"Laptop: http://localhost:{kwargs['server_port']} · phone on the home Wi-Fi: {APP_BASE_URL or '(set APP_BASE_URL)'}")
    if share_url:
        print(f"Share link (new at every start, copy it to your phone): {share_url}")
    demo.block_thread()


if __name__ == "__main__":
    main()
