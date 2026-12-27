"""How the page looks. All colours and typefaces are here and nowhere else. Magenta always means danger or people left behind; it is never decoration."""

from base64 import b64encode
from pathlib import Path

from prefab_ui.themes import Theme

INK, QUIET, LINE, PAPER = "#17262f", "#4a5c66", "#c3ced3", "#ffffff"
DANGER, WATER = "#a8124f", "#2f6f8f"
LAND, SEA, COAST = "#f8f6ee", "#a3c8da", "#2c5f78"  # the map: warm and light against cool and deeper
CREWS = (
    "#2a86c4",
    "#c96f00",
    "#5a3aa8",
    "#1a9a5c",
    INK,
)  # each crew keeps its colour, on the map and in the lists; its name is always beside it
PLANS = ("#8ab3c6", "#5f95ae", "#2f6f8f", "#17425a")  # saved plans in a comparison: the newest is the darkest
NOW = "#e3f0f6"  # what is going on at this moment
TO_MOVE = "#d3dbdf"  # beside them, how many people have to move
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


LOADING = f"{face('Barlow', 400, 'barlow-latin-400-normal.woff2')}body {{ background: {PAPER}; color: {INK}; font: 16px {TEXT}; }}"  # before the page is there
RULES = f"""
.pf-app-root {{ padding: 0; }}
h1, h2, .pf-card-title, .pf-dialog-title, .font-bold, .narrow {{ font-family: {NARROW}; font-weight: 600; letter-spacing: 0; }}
.pf-card-title, .pf-dialog-title {{ font-size: 1.375rem; line-height: 1.2; }}
.pf-card {{ --tw-ring-shadow: 0 0 #0000; box-shadow: none; border-top: 2px solid {INK}; border-radius: 0; background: none; overflow: visible; }}
.pf-card-header, .pf-card-content {{ padding-inline: 0; }}
@media (max-width: 1023px) {{
  .sheet:not(:empty) {{ position: fixed; inset: auto 0 0 0; z-index: 40; max-height: 75vh; overflow-y: auto; padding: 0 1rem 1rem; background: {PAPER}; box-shadow: 0 -8px 32px rgb(23 38 47 / 0.35); }}
}}
@media (max-width: 639px) {{  /* a phone: no room for the small curve, nor for Moved beside To move and Left */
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
.kind {{ flex: none; width: 6rem; padding: 2px 8px; text-align: center; font-size: 0.8125rem; font-weight: 600; background: {NOW}; color: {INK}; }}
.kind.evidence {{ background: {SEA}; }}
.kind.plan {{ background: {WATER}; color: {PAPER}; }}
.kind.dashboard {{ background: {INK}; color: {PAPER}; }}
.kind.search, .kind.other {{ background: {PAPER}; box-shadow: inset 0 0 0 1px {QUIET}; }}
.rule::after {{ content: ""; flex: 1; border-top: 1px solid {LINE}; }}
@media (min-width: 1024px) {{
  .talk {{ height: calc(100vh - 15rem); max-height: none; }}
  .sheet:not(:empty) ~ * .talk {{ height: 22rem; }}
}}
.scrolls > * {{ flex-shrink: 0; }}  /* the whole question scrolls, not the table inside it; the buttons stay in sight */
.sea {{ background: {SEA}; }}
.choices {{ gap: 0; }}
.choices > div {{ border: 1px solid {INK}; margin-top: -1px; padding-left: 14px; }}
.choices > div > label {{ display: block; flex: 1; padding: 12px 14px 12px 6px; font-size: 0.9375rem; line-height: 1.4; font-weight: 500; white-space: pre-line; }}
.choices > div > label::first-line {{ font-size: 1.125rem; font-weight: 600; }}
.choices > div:has([data-checked]) {{ background: {INK}; }}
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
        "background": PAPER,
        "foreground": INK,
        "card": PAPER,
        "card-foreground": INK,
        "popover": PAPER,
        "popover-foreground": INK,
        "primary": INK,
        "primary-foreground": PAPER,
        "secondary": "#e6edf0",
        "secondary-foreground": INK,
        "muted": "#edf2f4",
        "muted-foreground": QUIET,
        "accent": "#e6edf0",
        "accent-foreground": INK,
        "border": LINE,
        "input": "#7c8f99",
        "ring": WATER,
        "destructive": DANGER,
        "warning": "#235a76",
        "info": QUIET,
        "success": "#1f6b4a",
    }
    | {f"chart-{n}": colour for n, colour in enumerate((WATER, *CREWS[:4]), 1)},
    css=face("Barlow", 400, "barlow-latin-400-normal.woff2")
    + face("Barlow", 500, "barlow-latin-500-normal.woff2")
    + face("Barlow", 600, "barlow-latin-600-normal.woff2")
    + face("Barlow Semi Condensed", 600, "barlow-semi-condensed-latin-600-normal.woff2")
    + RULES,
)
