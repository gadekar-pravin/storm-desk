"""How the page looks. All colours and typefaces are here and nowhere else. Magenta always means danger or people left behind; it is never decoration."""

from base64 import b64encode
from pathlib import Path

from prefab_ui.themes import Theme

INK, QUIET, PAPER = "#17262f", "#4a5c66", "#ffffff"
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
TO_MOVE = "#d3dbdf"  # beside them, how many people have to move
FONTS = Path(__file__).parent / "static" / "fonts"
TEXT = "'Barlow', ui-sans-serif, system-ui, sans-serif"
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
h1, h2, .pf-card-title, .narrow {{ font-family: {NARROW}; font-weight: 600; letter-spacing: 0; }}
.pf-card-title {{ font-size: 1.375rem; line-height: 1.2; }}
.pf-card {{ --tw-ring-shadow: 0 0 #0000; box-shadow: none; border-top: 2px solid {INK}; border-radius: 0; background: none; overflow: visible; }}
.pf-card-header, .pf-card-content {{ padding-inline: 0; }}
@media (max-width: 1023px) {{
  .sheet:not(:empty) {{ position: fixed; inset: auto 0 0 0; z-index: 40; max-height: 75vh; overflow-y: auto; padding: 0 1rem 1rem; background: {PAPER}; box-shadow: 0 -8px 32px rgb(23 38 47 / 0.35); }}
}}
.pf-badge {{ border-radius: 0; }}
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
        "border": "#c3ced3",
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
