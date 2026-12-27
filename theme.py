"""How the page looks. All colours and typefaces are here and nowhere else. Magenta always means danger or people left behind; it is never decoration."""

from base64 import b64encode
from pathlib import Path

from prefab_ui.themes import Theme

INK, QUIET, LINE, PAPER = "#17262f", "#4a5c66", "#b9cdd7", "#ffffff"
DEEP, BLUE = "#123f56", "#1c5f80"  # the bar at the top and the headings; what can be pressed or is selected
PAGE, HAZE, SKY = "#eaf2f6", "#dbe8ee", "#cfe4ee"  # behind the panels, inside them, and labels without a warning
AMBER, SAND, CREAM, GOLD = "#7a4b00", "#fde7b8", "#fff8e6", "#e2b04a"  # be careful: High, waiting, not known. One step below danger
DANGER, WATER = "#a8124f", "#2f6f8f"
LAND, SEA, COAST = "#f8f6ee", "#a3c8da", "#2c5f78"  # the map: warm and light against cool and deeper
CREWS = (
    "#2a86c4",
    "#c96f00",
    "#5a3aa8",
    "#1a9a5c",
    INK,
)  # each crew keeps its colour, on the map and in the lists; its name is always beside it
PLANS = ("#6499b3", "#48829f", "#2a6483", "#17425a")  # saved plans in a comparison: the newest is the darkest
NOW = "#e3f0f6"  # what is going on at this moment
TO_MOVE = "#87939a"  # beside them, how many people have to move
FONTS = Path(__file__).parent / "static" / "fonts"
TEXT = "'Barlow', ui-sans-serif, system-ui, sans-serif"
CODE = "ui-monospace, 'SF Mono', Menlo, Consolas, monospace"  # the names of tools, nothing else
NARROW = "'Barlow Semi Condensed', 'Arial Narrow', sans-serif"


def stroke(crew: int, width: float) -> str:
    """The line of a crew. The fifth, the reserve, is dashed as well."""
    return f'stroke="{CREWS[crew]}" stroke-width="{width:.1f}"' + (' stroke-dasharray="6 4"' if crew == 4 else "")


def face(family: str, weight: int, file: str) -> str:
    """The page has no network, so the letters travel with it."""
    data = b64encode((FONTS / file).read_bytes()).decode()
    return f"@font-face {{ font-family: '{family}'; font-weight: {weight}; src: url(data:font/woff2;base64,{data}) format('woff2'); }}\n"


LOADING = f"{face('Barlow', 400, 'barlow-latin-400-normal.woff2')}body {{ background: {PAGE}; color: {INK}; font: 16px {TEXT}; }}"  # before the page is there
RULES = f"""
.pf-app-root {{ padding: 0; }}
h1, h2, .pf-card-title, .pf-dialog-title, .font-bold, .narrow {{ font-family: {NARROW}; font-weight: 600; letter-spacing: 0; }}
.pf-card-title, .pf-dialog-title {{ font-size: 1.375rem; line-height: 1.2; }}
h1, h2, h3, .pf-card-title, .pf-dialog-title {{ color: {DEEP}; }}
.bar {{ margin-inline: -1rem; padding: 0.75rem 1rem; background: {DEEP}; color: {PAPER}; --ring: {PAPER}; }}
.bar h1 {{ color: {PAPER}; }}
.bar .pf-button {{ background: none; color: {PAPER}; border-color: {SKY}; }}
.bar .pf-button:hover {{ background: {BLUE}; }}
.bar .pf-badge-variant-destructive {{ background: {PAPER}; }}
@media (min-width: 640px) {{ .bar {{ margin-inline: -2rem; padding-inline: 2rem; }} }}
.pf-card {{ --tw-ring-shadow: 0 0 #0000; box-shadow: none; border-top: 4px solid {WATER}; border-radius: 0; padding: 1.125rem 1.25rem; overflow: visible; }}
.pf-card-header, .pf-card-content {{ padding-inline: 0; }}
.part {{ border-top: 4px solid {WATER}; }}
.pf-table-head {{ color: {WATER}; }}
.snug :is(th, td) {{ padding-inline: 4px; white-space: normal; }}
.pf-tabs-trigger[data-active] {{ background: {BLUE}; color: {PAPER}; }}
.pf-badge-variant-warning {{ background: {SAND}; color: {AMBER}; }}
.pf-badge-variant-info {{ background: {SKY}; color: {INK}; }}
.pf-alert {{ background: {CREAM}; border-color: {GOLD}; }}
.pf-input, .pf-select-trigger, .pf-dialog-content {{ background: {PAPER}; }}
@media (max-width: 1023px) {{
  .sheet:not(:empty) {{ position: fixed; inset: auto 0 0 0; z-index: 40; max-height: 75vh; overflow-y: auto; padding: 0 1rem 1rem; background: {PAPER}; box-shadow: 0 -8px 32px rgb(23 38 47 / 0.35); }}
}}
@media (max-width: 639px) {{  /* a phone: no room for the small curve, nor for Moved beside To move and Left */
  .pf-card {{ margin-inline: -1rem; padding-inline: 1rem; }}
  .pf-card > .scene {{ width: calc(100% + 2rem); margin-inline: -1rem; }}
  .places :is(th, td) {{ padding-inline: 3px; }}
  .places :is(th, td) button {{ padding-inline: 0; }}
  .places.flood :is(th, td):nth-child(3), .places.flood :is(th, td):nth-child(6):not(:last-child) {{ display: none; }}
}}
.pf-badge, .pf-dialog-close {{ border-radius: 0; }}
[data-sonner-toast][data-styled=true] {{ font: 500 0.875rem/1.4 {TEXT}; background: {PAPER}; color: {INK}; border: 1px solid {INK}; border-radius: 0; }}
.pf-progress, .pf-progress-track, .pf-progress-indicator, .pf-slider-track, .pf-slider-range {{ border-radius: 0; }}
.behind, .behind .pf-progress, .behind .pf-progress-track {{ background: {DANGER}; }}
.pf-progress-indicator.water {{ background: {WATER}; }}
.talk {{ display: flex; flex-direction: column-reverse; max-height: 60vh; overflow-y: auto; }}
.talk > * {{ margin-bottom: auto; }}  /* a short conversation starts at the top */
.talk:has(~ .rest) {{ max-height: 48vh; }}  /* so that the next step of a replay is in sight */
.tick {{ display: flex; flex: none; align-items: center; justify-content: center; width: 24px; height: 24px; background: {WATER}; color: {PAPER}; }}
.tick.no {{ background: {PAPER}; color: {INK}; box-shadow: inset 0 0 0 2px {INK}; }}
.now {{ padding: 0.75rem 1rem; background: {NOW}; border-left: 4px solid {WATER}; }}
.work {{ padding: 0.25rem 1.25rem 1.25rem; background: {PAPER}; border-top: 4px solid {WATER}; }}
.kind {{ flex: none; width: 6rem; padding: 2px 8px; text-align: center; font-size: 0.8125rem; font-weight: 600; background: {NOW}; color: {INK}; }}
.kind.evidence {{ background: {SEA}; }}
.kind.plan {{ background: {BLUE}; color: {PAPER}; }}
.kind.dashboard {{ background: {DEEP}; color: {PAPER}; }}
.kind.search, .kind.other {{ background: {PAPER}; box-shadow: inset 0 0 0 1px {QUIET}; }}
.scene {{ display: block; max-width: none; width: calc(100% + 2.5rem); margin-inline: -1.25rem; height: 11rem; object-fit: cover; object-position: 50% 70%; }}
.pf-card:has(> .scene) {{ padding-top: 0; }}
.call {{ position: relative; }}
.call:hover {{ background: {HAZE}; }}
.call-name {{ position: static; height: auto; min-height: 0; padding: 0; justify-content: flex-start; white-space: normal; text-align: left; color: {INK}; font-size: 1rem; line-height: 1.35; }}
.call-name::after {{ content: ""; position: absolute; inset: 0; }}  /* the whole line can be clicked */
.call-name:focus-visible::after {{ outline: 2px solid {BLUE}; }}
.call:not(.work .call) .kind {{ width: auto; padding: 0 8px; font-size: 0.75rem; }}
.call:not(.work .call) .tick {{ width: 20px; height: 20px; margin-top: 1px; }}
.pf-dialog-content:has(.call-window) {{ width: min(60rem, calc(100vw - 1.5rem)); max-width: none; text-align: left; }}
.pf-dialog-content:has(.call-window) > * {{ min-width: 0; text-align: left; }}
.pf-dialog-content:has(.call-window) .pf-dialog-title {{ padding-right: 1.5rem; }}
.call-body pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
.call-body pre code {{ white-space: inherit; }}
.pf-dialog-content:has(.call-window) .pf-dialog-description {{ font-family: {CODE}; }}
.call-body {{ height: 60vh; overflow-y: auto; border-block: 1px solid {LINE}; padding: 0.75rem 0.25rem; }}
.facts {{ display: grid; grid-template-columns: minmax(6rem, max-content) minmax(0, 1fr); gap: 4px 1.5rem; }}
.pack {{ padding: 0.75rem; background: {PAPER}; border: 1px solid {WATER}; }}
.pack.closed {{ background: none; border: 1px dashed {QUIET}; color: {QUIET}; }}
.chip {{ padding: 1px 6px; font: 0.8125rem {CODE}; border: 1px solid {BLUE}; color: {BLUE}; background: {PAPER}; }}
.chip.received {{ background: {BLUE}; color: {PAPER}; }}
.chip.closed {{ background: none; border: 1px dashed {QUIET}; color: {QUIET}; }}
.chip.sample {{ width: 1.5rem; height: 1rem; }}
.walker {{ offset-distance: 100%; offset-rotate: 0deg; }}
.piece {{ padding: 0.5rem 0.75rem; border-left: 4px solid {LINE}; }}
.piece.now {{ border-color: {WATER}; }}
.piece pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
.piece pre code {{ white-space: inherit; }}
@media (prefers-reduced-motion: no-preference) {{  /* two names for the same walk: a new name starts it again when Play is pressed */
  .still .walker {{ animation: walk 1.4s ease-in-out both; }}
  .show .walker {{ animation: walk-again 1.4s ease-in-out both; }}
  .still .arrived {{ animation: appear 0.2s 1.3s both; }}
  .show .arrived {{ animation: appear-again 0.2s 1.3s both; }}
  .pack.new, .show .appears {{ animation: rise 0.5s ease-out both; }}
  .grows .pf-progress-indicator {{ transition: all 1.2s ease-out; }}
  @keyframes walk {{ from {{ offset-distance: 0%; }} }}
  @keyframes walk-again {{ from {{ offset-distance: 0%; }} }}
  @keyframes appear {{ from {{ opacity: 0; }} }}
  @keyframes appear-again {{ from {{ opacity: 0; }} }}
  @keyframes rise {{ from {{ opacity: 0; transform: translateY(12px); }} }}
}}
.moments .pf-tabs-list {{ display: flex; flex-wrap: wrap; justify-content: flex-start; height: auto; }}
.rule::after {{ content: ""; flex: 1; border-top: 1px solid {LINE}; }}
@media (min-width: 1024px) {{
  .talk {{ height: calc(100vh - 15rem); max-height: none; }}
  .sheet:not(:empty) ~ * .talk {{ height: 22rem; }}
}}
.scrolls > * {{ flex-shrink: 0; }}  /* the whole question scrolls, not the table inside it; the buttons stay in sight */
.sea {{ background: {SEA}; }}
.choices {{ gap: 0; }}
.choices > div {{ background: {PAPER}; border: 1px solid {WATER}; margin-top: -1px; padding-left: 14px; }}
.choices > div > label {{ display: block; flex: 1; padding: 12px 14px 12px 6px; font-size: 0.9375rem; line-height: 1.4; font-weight: 500; white-space: pre-line; }}
.choices > div > label::first-line {{ font-size: 1.125rem; font-weight: 600; }}
.choices.short > div > label {{ padding-block: 9px; }}
.choices.short > div > label::first-line {{ font-size: 1rem; }}
.choices > div:has([data-checked]) {{ background: {BLUE}; }}
.choices > div:has([data-checked]) > label {{ color: {PAPER}; }}
.choices [data-checked].pf-radio-group-item {{ background: {PAPER}; border-color: {PAPER}; }}
"""

THEME = Theme(
    mode="light",
    gradient=False,
    light_css={
        "radius": "0",
        "font-sans": TEXT,
        "font-mono": CODE,
        "background": PAGE,
        "foreground": INK,
        "card": PAPER,
        "card-foreground": INK,
        "popover": PAPER,
        "popover-foreground": INK,
        "primary": BLUE,
        "primary-foreground": PAPER,
        "secondary": HAZE,
        "secondary-foreground": INK,
        "muted": HAZE,
        "muted-foreground": QUIET,
        "accent": HAZE,
        "accent-foreground": INK,
        "border": LINE,
        "input": "#6b808b",
        "ring": WATER,
        "destructive": DANGER,
        "warning": AMBER,
        "info": BLUE,
        "success": "#1f6b4a",
    }
    | {f"chart-{n}": colour for n, colour in enumerate((WATER, *CREWS[:4]), 1)},
    css=face("Barlow", 400, "barlow-latin-400-normal.woff2")
    + face("Barlow", 500, "barlow-latin-500-normal.woff2")
    + face("Barlow", 600, "barlow-latin-600-normal.woff2")
    + face("Barlow Semi Condensed", 600, "barlow-semi-condensed-latin-600-normal.woff2")
    + RULES,
)
