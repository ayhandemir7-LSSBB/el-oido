"""El Oído look (design C, locked 8 Dec 2026): colours, fonts and CSS for the practice app.

Use in app.py:  demo.launch(**theme.LAUNCH, allowed_paths=[...])
Gradio 6 takes theme and css in launch(), not in gr.Blocks().
"""
import inspect

import gradio as gr

# Base colours
CREAM = "#FFF7EF"          # page background (taken from option B)
PANEL = "#FFFFFF"          # cards
BORDER = "#EFE3D6"
BORDER_STRONG = "#E2D3C3"
TINT = "#F7EEE4"           # empty count pads
LANE_BG = "#FBF5EE"        # empty lane
TEXT = "#2B1D14"
MUTED = "#6B5547"
ACCENT = "#1E5E3B"         # forest green: buttons, playhead, the beat playing now
ACCENT_DARK = "#14432A"
ACCENT_TINT = "#E4EFE7"
ACCENT_LINE = "#A8CDB4"
ON2_RING = "#3F8F5F"       # ring on counts 2 and 6 (On2)

# One colour per layer lane; a layer not listed here is drawn grey
LAYER_COLORS = {"lead": "#6D28D9", "coro": "#A78BFA", "congas": "#EA580C", "timbal": "#CA8A04",
                "bass": "#1E3A8A", "vibes": "#0891B2", "piano": "#DB2777", "maracas": "#78716C",
                "drums": "#44403C", "other": "#0891B2", "guitar": "#0F766E",
                # cloud lanes (EO-04b): solo only
                "brass": "#B45309", "piano2": "#9D174D", "woodwind": "#4D7C0F", "violin": "#7F1D1D"}
OTHER_LAYER = "#A8A29E"

# Song sections: colour rises with the energy of the song
SECTION_COLORS = {"intro": "#EADFD2", "verse": "#D6E7F3", "montuno": "#BFDCC8", "mambo": "#F4D27E",
                  "solo": "#E9D8F0", "ending": "#EADFD2"}
OTHER_SECTION = "#EADFD2"

# Events: (tag background, text and icon colour); the same wherever the event shows
EVENT_COLORS = {"break": ("#FFEDD5", "#9A3412"), "mambo": ("#FBEBC0", "#854D0E"),
                "coro": ("#EDE9FE", "#5B21B6"), "hit": ("#DCEBDF", "#1E5E3B")}
OTHER_EVENT = (ACCENT_TINT, ACCENT_DARK)

# Marks in the song map (overview): stronger colours so they read at a few pixels wide
OV_MARK_COLORS = {"break": "#EA580C", "mambo": "#B8860B", "coro": "#7C3AED"}

# Gradio theme for the plain parts (tabs, buttons, text boxes)
_LOOK = dict(
    body_background_fill=CREAM, body_text_color=TEXT, body_text_color_subdued=MUTED,
    background_fill_primary=PANEL, background_fill_secondary=CREAM,
    block_background_fill=PANEL, block_border_color=BORDER, border_color_primary=BORDER,
    button_primary_background_fill=ACCENT, button_primary_background_fill_hover=ACCENT_DARK,
    button_primary_text_color="#FFFFFF", button_secondary_background_fill=PANEL,
    button_secondary_border_color=BORDER_STRONG, button_secondary_text_color=TEXT,
    input_background_fill=PANEL, input_border_color=BORDER_STRONG,
    color_accent=ACCENT, color_accent_soft=ACCENT_TINT, link_text_color=ACCENT,
    slider_color=ACCENT, loader_color=ACCENT, checkbox_background_color_selected=ACCENT,
)
# Same colours in dark mode, so a phone in dark mode still shows the light design
# (only for settings that have a dark version)
_SETTINGS = inspect.signature(gr.themes.Base.set).parameters
_DARK = {k + "_dark": v for k, v in _LOOK.items() if k + "_dark" in _SETTINGS}

THEME = gr.themes.Base(
    font=[gr.themes.GoogleFont("Inter"), "system-ui", "sans-serif"],
    font_mono=[gr.themes.GoogleFont("IBM Plex Mono"), "monospace"],
).set(**_LOOK, **_DARK, block_radius="14px", button_large_radius="10px", layout_gap="10px")

# CSS for the custom components (class names start with eo-) and a phone-first page
CSS = f"""
.gradio-container {{ max-width: 1180px !important; width: 100% !important; margin: 0 auto !important; padding: 0 8px !important; }}
/* Phone: the screen sets the width. Laptop: up to 1180 px, the Song tab in two columns (eo-main | eo-side, they stack
   when narrow). A tab with elem_classes="eo-narrow" stays phone-like (640 px). No @media here: Gradio rewrites the
   selectors inside @media so .gradio-container no longer matches. */
.eo-narrow {{ max-width: 640px; margin: 0 auto; width: 100%; }}
footer {{ display: none !important; }}
.html-container:has(.eo) {{ padding: 0 !important; }}
[role="tablist"] {{ background: {BORDER}; border-radius: 10px; padding: 4px; gap: 4px; border: 0 !important; }}
[role="tab"] {{ border-radius: 8px !important; border: 0 !important; color: {MUTED} !important; font-weight: 600; min-height: 40px; }}
[role="tab"][aria-selected="true"] {{ background: {PANEL} !important; color: {TEXT} !important; }}
[role="tab"][aria-selected="true"]::after {{ display: none !important; }}

.eo {{ font-family: Inter, system-ui, sans-serif; color: {TEXT}; }}
.eo button {{ font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; }}
.eo-mono {{ font-family: 'IBM Plex Mono', monospace; }}
.eo-muted {{ color: {MUTED}; }}
.eo-card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 14px; }}

.eo-header {{ display: flex; align-items: center; justify-content: space-between; padding: 6px 4px 0; }}
.eo-brand {{ display: flex; align-items: center; gap: 10px; font-size: 17px; font-weight: 700; }}
.eo-brand img {{ width: 38px; height: 38px; }}
.eo-chip {{ font-family: 'IBM Plex Mono', monospace; font-size: 11px; font-weight: 600; border-radius: 6px; padding: 3px 8px; background: {PANEL}; border: 1px solid {BORDER_STRONG}; }}
.eo-chip.soft {{ background: #F1E6DA; border-color: #F1E6DA; color: {MUTED}; }}
.eo-chip.accent {{ color: {ACCENT}; border-color: {ACCENT}; }}
.eo-chip.ok {{ color: {ACCENT_DARK}; background: {ACCENT_TINT}; border-color: {ACCENT_LINE}; }}
.eo-progress {{ height: 4px; border-radius: 2px; background: {BORDER}; margin: 8px 4px 0; }}
.eo-progress div {{ height: 4px; border-radius: 2px; background: {ACCENT}; }}

.eo-title {{ padding: 0 4px; }}
.eo-title h1 {{ margin: 0; font-size: 24px; line-height: 1.15; font-weight: 700; }}
.eo-title .eo-row {{ display: flex; align-items: baseline; gap: 8px; }}
.eo-chips {{ display: flex; gap: 6px; margin-top: 8px; flex-wrap: wrap; }}

.eo-lanes {{ padding: 10px 10px 8px; --name: 58px; --row: 22px; }}
.eo-lanes.mix {{ --name: 106px; --row: 30px; }}
.eo-lanes-grid {{ display: flex; gap: 8px; }}
.eo-names {{ width: var(--name); flex: none; }}
.eo-strip-gap {{ height: 30px; display: flex; align-items: flex-end; gap: 4px; padding-bottom: 2px; box-sizing: border-box; font-family: 'IBM Plex Mono', monospace; font-size: 10px; font-weight: 600; color: {MUTED}; text-transform: uppercase; letter-spacing: 0.04em; }}
.eo-head-solo {{ width: 26px; text-align: center; flex: none; }}
.eo-head-mute {{ flex: 1; padding-left: 7px; }}
.eo-lane-label {{ height: var(--row); display: flex; align-items: center; gap: 4px; }}
.eo-name {{ flex: 1; display: flex !important; align-items: center; gap: 5px; height: 28px; font-family: 'IBM Plex Mono', monospace !important; font-size: 11px !important; text-align: left; }}
.eo-name i {{ width: 8px; height: 8px; border-radius: 2px; display: inline-block; flex: none; }}
.eo-solo {{ flex: none; width: 26px; height: 26px; border-radius: 6px !important; border: 1px solid {BORDER_STRONG} !important; font-family: 'IBM Plex Mono', monospace !important; font-size: 11px !important; font-weight: 600 !important; color: {MUTED} !important; }}
.eo-solo[aria-pressed="true"] {{ background: {ACCENT} !important; border-color: {ACCENT} !important; color: #FFFFFF !important; }}
.eo-mute {{ height: 26px !important; padding: 0 6px !important; border: 1px solid {BORDER_STRONG} !important; border-radius: 6px !important; background: {PANEL} !important; overflow: hidden; white-space: nowrap; }}
.eo-mute[aria-pressed="true"] {{ background: #F1E6DA !important; border-color: {BORDER_STRONG} !important; }}
.eo-lane-label.off .eo-name {{ color: {MUTED} !important; text-decoration: line-through; }}
.eo-view {{ flex: 1; position: relative; overflow: hidden; }}
.eo-reel {{ position: relative; will-change: transform; }}
.eo-strip {{ position: relative; height: 30px; }}
.eo-strip .seg {{ position: absolute; top: 0; height: 16px; font-family: 'IBM Plex Mono', monospace; font-size: 9px; padding: 2px 3px; box-sizing: border-box; overflow: hidden; white-space: nowrap; border-right: 1px solid {PANEL}; text-transform: uppercase; color: {TEXT}; }}
.eo-strip .mark {{ position: absolute; top: 18px; width: 0; height: 0; border-left: 5px solid transparent; border-right: 5px solid transparent; border-top: 8px solid {ACCENT}; margin-left: -5px; }}
.eo-lane-row {{ height: var(--row); display: flex; align-items: center; }}
.eo-track {{ flex: 1; position: relative; height: 12px; background: {LANE_BG}; border-radius: 3px; }}
.eo-track span {{ position: absolute; top: 0; height: 12px; border-radius: 3px; opacity: var(--lv, 1); }}
.eo-lane-row.off .eo-track span {{ opacity: 0.18; }}
.eo-ones {{ position: absolute; left: 0; right: 0; top: 30px; bottom: 0; pointer-events: none; z-index: 1; }}
.eo-ones i {{ position: absolute; top: 0; bottom: 0; width: 1px; background: rgba(43, 29, 20, 0.18); }}
.eo-playhead {{ position: absolute; top: 26px; bottom: -2px; width: 2px; margin-left: -1px; background: {ACCENT}; z-index: 2; }}
.eo-hint {{ margin-top: 6px; font-size: 11px; color: {MUTED}; }}
.eo-mixing, .eo-mix-error {{ display: none; font-family: 'IBM Plex Mono', monospace; font-size: 11px; color: {MUTED}; }}
.eo-player.mixing .eo-mixing, .eo-player.mix-error .eo-mix-error {{ display: inline; }}
.eo-player.mix-error .eo-mix-error {{ color: #B91C1C; }}

.eo-player {{ padding: 2px 4px 0; }}
.eo-player-row {{ display: flex; align-items: center; gap: 12px; }}
/* Mini player: pinned to the bottom while the player is scrolled away (.away is set by PLAYER_JS) */
.eo-mini {{ display: none; position: fixed; left: 12px; right: 12px; bottom: calc(12px + env(safe-area-inset-bottom)); z-index: 1000; max-width: 560px; margin: 0 auto; align-items: center; gap: 10px; padding: 8px 10px; background: {PANEL}; border: 1px solid {BORDER}; border-radius: 14px; box-shadow: 0 6px 24px rgba(43, 29, 20, 0.18); }}
.eo-player.away .eo-mini {{ display: flex; }}
.eo-mini .eo-play {{ width: 44px; height: 44px; }}
.eo-mini .eo-btn {{ margin: 0; }}
.gradio-container {{ padding-bottom: 84px !important; }}

.eo-lyrics {{ padding: 10px 14px 10px; }}
.eo-ly-head {{ display: flex; justify-content: space-between; align-items: center; font-size: 12px; font-weight: 600; color: {MUTED}; }}
.eo-ly-list {{ padding-top: 6px; }}
.eo-ly-line {{ display: block; width: 100%; text-align: left; padding: 5px 8px; border-radius: 8px; opacity: 0.4; }}
.eo-ly-line b {{ display: block; font-size: 15px; line-height: 1.3; font-weight: 700; color: {TEXT}; }}
.eo-ly-line span {{ display: block; font-size: 12.5px; line-height: 1.3; color: {MUTED}; }}
.eo-ly-line.next {{ opacity: 0.6; }}
.eo-ly-line.now {{ opacity: 1; background: {ACCENT_TINT}; }}
.eo-ly-line.blank {{ visibility: hidden; }}
.eo-ly-list.fresh {{ animation: eo-ly-in 0.3s ease-out; }}
@keyframes eo-ly-in {{ from {{ transform: translateY(8px); }} to {{ transform: none; }} }}
.eo-spot {{ display: flex; align-items: center; gap: 10px; font-size: 13px; }}
.eo-spot .eo-btn {{ margin: 0; }}
.eo-ly-none {{ padding: 14px 0 6px; font-size: 14px; text-align: center; }}
@media (prefers-reduced-motion: reduce) {{ .eo-ly-list.fresh {{ animation: none; }} }}
/* laptop: the side column (moments, standouts, choreo) scrolls inside its own box, so it never stretches the page */
@media (min-width: 900px) {{ .eo-side .eo-moments {{ max-height: 460px; overflow-y: auto; }} }}
.eo-play {{ flex: none; width: 52px; height: 52px; border-radius: 50% !important; background: {ACCENT} !important; color: #FFFFFF !important; display: flex; align-items: center; justify-content: center; }}
.eo-play .pause, .eo-player.playing .eo-play .go {{ display: none; }}
.eo-player.playing .eo-play .pause {{ display: block; }}
.eo-slider {{ flex: 1; position: relative; cursor: pointer; }}
.eo-slider-bar {{ display: flex; gap: 3px; height: 24px; }}
.eo-slider-bar div {{ border-radius: 6px; }}
.eo-knob {{ position: absolute; top: -1px; width: 26px; height: 26px; margin-left: -13px; border-radius: 50%; border: 3px solid {ACCENT}; background: {PANEL}; box-sizing: border-box; pointer-events: none; }}
/* Song map: the whole song in one picture (overview_html) */
.eo-ov {{ padding: 12px 12px 10px; }}
.eo-ov-top {{ display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 8px; }}
.eo-ov-top b {{ font-size: 14px; }}
.eo-ov-top span {{ font-size: 11px; color: {MUTED}; }}
.eo-ov-grid {{ display: flex; gap: 6px; }}
.eo-ov-names {{ flex: none; width: 52px; display: flex; flex-direction: column; gap: 3px; }}
.eo-ov-tracks {{ flex: 1; min-width: 0; position: relative; display: flex; flex-direction: column; gap: 3px; }}
.eo-ov-name {{ font-family: 'IBM Plex Mono', monospace; font-size: 9px; line-height: 10px; color: {MUTED}; display: flex; align-items: center; gap: 4px; white-space: nowrap; overflow: hidden; }}
.eo-ov-name i {{ width: 7px; height: 7px; border-radius: 2px; flex: none; }}
.eo-ov-track {{ position: relative; cursor: pointer; }}
.eo-ov-sec {{ height: 32px; }}
.eo-ov-sec .seg {{ position: absolute; top: 0; bottom: 0; box-sizing: border-box; border-right: 2px solid {PANEL}; border-radius: 4px; padding: 3px 4px; overflow: hidden; white-space: nowrap; font-family: 'IBM Plex Mono', monospace; color: {TEXT}; }}
.eo-ov-sec .seg b {{ display: block; font-size: 9px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.02em; }}
.eo-ov-sec .seg span {{ display: block; font-size: 9px; color: {MUTED}; }}
.eo-ov-ev {{ height: 14px; }}
.eo-ov-ev i {{ position: absolute; top: 1px; width: 4px; height: 12px; margin-left: -2px; border-radius: 2px; }}
.eo-ov-hit {{ height: 8px; }}
.eo-ov-hit i {{ position: absolute; top: 0; width: 1px; height: 8px; background: {ACCENT}; opacity: 0.35; }}
.eo-ov-lane {{ height: 10px; background: linear-gradient({LANE_BG}, {LANE_BG}) center / 100% 6px no-repeat; }}
.eo-ov-lane span {{ position: absolute; top: 2px; height: 6px; border-radius: 2px; opacity: var(--lv, 1); }}
.eo-track span.lv, .eo-ov-lane span.lv {{ border-radius: 0; }}   /* level blocks join into one bar */
.eo-ov-ruler {{ position: relative; height: 14px; cursor: pointer; font-family: 'IBM Plex Mono', monospace; font-size: 9px; color: {MUTED}; }}
.eo-ov-ruler span {{ position: absolute; top: 2px; transform: translateX(-50%); }}
.eo-ov-ruler span:first-child {{ transform: none; }}
.eo-ov-line {{ position: absolute; top: -2px; bottom: 14px; width: 2px; margin-left: -1px; background: {ACCENT}; border-radius: 1px; pointer-events: none; }}

.eo-legend {{ display: flex; flex-wrap: wrap; gap: 2px 12px; margin-top: 6px; font-size: 11px; color: {MUTED}; }}
.eo-legend span {{ display: flex; align-items: center; gap: 4px; }}
.eo-legend i {{ width: 8px; height: 8px; border-radius: 2px; display: inline-block; }}
.eo-controls {{ display: flex; align-items: center; gap: 8px; margin-top: 8px; }}
.eo-time b {{ font-size: 15px; }}
.eo-btn {{ height: 44px; padding: 0 12px !important; border-radius: 8px !important; background: {PANEL} !important; border: 1px solid {BORDER_STRONG} !important; font-family: 'IBM Plex Mono', monospace !important; font-size: 12px !important; font-weight: 600 !important; }}
.eo-btn[aria-pressed="true"] {{ background: {ACCENT_TINT} !important; border-color: {ACCENT_LINE} !important; color: {ACCENT_DARK} !important; }}

.eo-count {{ padding: 10px 12px; }}
.eo-count-head {{ display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: {MUTED}; }}
.eo-count-head b {{ font-family: 'IBM Plex Mono', monospace; font-size: 13px; color: {TEXT}; }}
.eo-count-head .eo-btn {{ width: 44px; padding: 0 !important; font-size: 13px !important; }}
.eo-count-head .eo-fold {{ width: 56px; font-family: Inter, system-ui, sans-serif !important; }}
.eo-count-off {{ display: none; font-size: 12px; color: {MUTED}; }}
.eo-count.folded .eo-count-body, .eo-count.folded [data-shift], .eo-count.folded .eo-count-now {{ display: none; }}
.eo-count.folded .eo-count-off {{ display: inline; }}
.eo-pads, .eo-tags {{ display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 2px; margin-top: 8px; }}
.eo-pads {{ justify-items: center; font-family: 'IBM Plex Mono', monospace; font-size: 16px; font-weight: 600; }}
.eo-pads span {{ width: 38px; height: 38px; border-radius: 50%; display: flex; align-items: center; justify-content: center; background: {TINT}; box-sizing: border-box; }}
.eo-pads span.on2 {{ background: none; border: 3px solid {ON2_RING}; color: {ACCENT_DARK}; }}
.eo-pads span.now {{ background: {ACCENT}; border: 0; color: #FFFFFF; }}
.eo-tags {{ font-size: 11px; font-weight: 600; min-height: 18px; }}
.eo-tag {{ border-radius: 6px; padding: 2px 8px; justify-self: start; white-space: nowrap; }}

.eo-moments {{ font-size: 13px; }}
.eo-moment {{ display: flex; align-items: center; gap: 10px; padding: 6px 10px; border-bottom: 1px solid #F7EEE4; }}
.eo-moment:last-child {{ border-bottom: 0; }}
.eo-moment .t {{ width: 36px; font-size: 12px; }}
.eo-moment .bc {{ width: 58px; font-size: 11px; color: {MUTED}; }}
.eo-moment .what {{ flex: 1; font-weight: 600; }}
.eo-moment .what span {{ font-weight: 400; font-size: 12px; color: {MUTED}; }}
.eo-moment button {{ width: 40px; height: 40px; border-radius: 8px !important; display: flex; align-items: center; justify-content: center; flex: none; }}

.eo-question {{ padding: 12px 14px; }}
.eo-question h1 {{ margin: 4px 0; font-size: 24px; line-height: 1.15; font-weight: 700; }}
.eo-question p {{ margin: 0; font-size: 13px; line-height: 1.4; color: {MUTED}; }}
.eo-stop {{ padding: 10px; }}
.eo-stop-row {{ display: flex; align-items: center; gap: 8px; height: 18px; }}
.eo-stop-row .name {{ width: 54px; flex: none; font-family: 'IBM Plex Mono', monospace; font-size: 11px; }}
.eo-cells {{ flex: 1; display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 2px; height: 10px; }}
.eo-cells span {{ border-radius: 2px; }}
.eo-cells span.hidden {{ background: repeating-linear-gradient(135deg, {BORDER} 0 2px, {LANE_BG} 2px 7px); }}
.eo-stop-head {{ height: auto; margin-bottom: 4px; }}
.eo-stop-head .eo-cells {{ height: auto; text-align: center; font-family: 'IBM Plex Mono', monospace; font-size: 11px; }}
.eo-stop-head .q {{ color: {ACCENT}; font-weight: 600; }}
.eo-big {{ width: 100%; height: 50px; border-radius: 10px !important; background: {ACCENT} !important; color: #FFFFFF !important; display: flex; align-items: center; justify-content: center; gap: 10px; font-size: 15px; font-weight: 600; }}
.eo-score {{ display: flex; align-items: center; gap: 8px; white-space: nowrap; padding: 0 4px; font-family: 'IBM Plex Mono', monospace; font-size: 12px; }}
.eo-answers {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; font-size: 14px; font-weight: 600; }}
.eo-answer {{ height: 60px; border-radius: 12px !important; background: {PANEL} !important; border: 1px solid {BORDER} !important; display: flex; align-items: center; gap: 8px; padding: 0 8px !important; text-align: left; line-height: 1.2; }}
.eo-answer .icon {{ flex: none; width: 34px; height: 34px; border-radius: 8px; display: flex; align-items: center; justify-content: center; }}
.eo-answer.right {{ border: 2px solid {ACCENT} !important; }}
.eo-answer.wrong {{ border: 2px solid #B91C1C !important; }}
.eo-answer .mark {{ margin-left: auto; font-size: 12px; }}
"""

LAUNCH = dict(theme=THEME, css=CSS)
