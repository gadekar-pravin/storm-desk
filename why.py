"""Three parts of the page "How it works": why MCP, why the AI does not get every tool, and why Prefab. Each picture has a Play button."""

from __future__ import annotations

from html import escape
from inspect import getsource
from textwrap import dedent

from prefab_ui.actions import SetInterval, SetState
from prefab_ui.components import (
    Badge,
    Button,
    Card,
    CardContent,
    CardHeader,
    CardTitle,
    Code,
    Column,
    Div,
    Else,
    Grid,
    Heading,
    Icon,
    If,
    Muted,
    Page,
    Pages,
    Progress,
    Radio,
    RadioGroup,
    Row,
    Slider,
    Svg,
    Tab,
    Tabs,
    Text,
)
from prefab_ui.components.charts import ChartSeries, LineChart
from prefab_ui.rx import Rx

from theme import AMBER, BLUE, INK, LINE, NARROW, PAPER, QUIET, WATER

STATE = {"how_play": "", "how_way": "mcp", "how_case": "case1", "how_moment": "moment1", "how_bars": True, "how_part": 5, "how_limit": 100}


def stop(kind: str) -> SetState:
    """A click on a step ends this show, not another one. Play is ready again at the next tick."""
    return SetState("how_play", f"{{{{ how_play == '{kind}' ? 'stop' : how_play }}}}")


def play(kind: str, name: str, last: int, wait: int, before: tuple = (), word: str = "") -> None:
    """Go through the steps once, then stop. One show at a time. The timer has one more tick after a stop, which must not move the step."""
    steps = [f"'{word}{n}'" if word else str(n) for n in range(1, last + 1)]
    following = "".join(f"$event == {n} ? {step} : " for n, step in enumerate(steps[1:], 1))
    Button(
        f"{{{{ how_play == '{kind}' ? 'Playing' : 'Play' }}}}",
        icon="play",
        css_class="self-start",
        disabled="{{ how_play != '' }}",
        on_click=[
            SetState("how_play", kind),
            SetState(name, f"{word}1" if word else 1),
            *before,
            SetInterval(
                wait,
                count=last - 1,
                while_=f"{{{{ how_play == '{kind}' }}}}",
                on_tick=SetState(name, f"{{{{ how_play == '{kind}' ? ({following}{name}) : {name} }}}}"),
                on_complete=SetState("how_play", ""),
            ),
        ],
    )


def facts(*all_: tuple[str, str, str]) -> None:
    with Grid(columns={"default": 1, "md": 3}, gap=4):
        for icon, title, text in all_:
            with Row(gap=3, align="start"):
                with Div(css_class="tick"):
                    Icon(icon, size="sm")
                with Column(gap=0, css_class="min-w-0"):
                    Text(title, css_class="font-semibold")
                    Text(text)


# ---------- the pictures ----------
def way(points: tuple, on: bool, dashed: bool = False) -> str:
    (x0, y0), (x, y) = points[-2:]
    dx, dy = (x > x0) - (x < x0), (y > y0) - (y < y0)
    line = " L".join(f"{a} {b}" for a, b in (*points[:-1], (x - 9 * dx, y - 9 * dy)))
    head = f"M{x} {y} L{x - 11 * dx - 6 * dy} {y - 11 * dy - 6 * dx} L{x - 11 * dx + 6 * dy} {y - 11 * dy + 6 * dx} Z"
    colour, more = BLUE if on else LINE, ' stroke-dasharray="5 5"' if dashed else ""
    return f'<path d="M{line}" fill="none" stroke="{colour}" stroke-width="{4 if on else 2}"{more}/><path d="{head}" fill="{colour}"/>'


def box(x: int, y: int, wide: int, high: int, name: str, more: str, on: bool) -> str:
    fill, ink, small = (BLUE, PAPER, PAPER) if on else (PAPER, INK, QUIET)
    top = y + high / 2 - 4
    return (
        f'<rect x="{x}" y="{y}" width="{wide}" height="{high}" fill="{fill}" stroke="{BLUE if on else WATER}" stroke-width="1.5"/>'
        f'<g text-anchor="middle"><text x="{x + wide / 2}" y="{top:g}" font-size="18" fill="{ink}">{name}</text>'
        f'<text x="{x + wide / 2}" y="{top + 19:g}" font-size="14.5" fill="{small}">{more}</text></g>'
    )


def drawing(high: int, says: str, inside: str) -> str:
    return (
        f'<svg viewBox="0 0 470 {high}" role="img" aria-label="{escape(says)}" '
        f'style="display:block;width:100%;height:auto;font:600 18px {NARROW.replace(chr(34), "")}">{inside}</svg>'
    )


# ---------- why MCP ----------
USERS = (("AI", "duty officer"), ("Your page", "coordinator"), ("Observer page", "read-only"))
OWN = ("in the AI app", "for the page", "for the observer page")
CASES = (  # what happens, who does it, how the guard refuses it, and what it means in each way
    (
        "The AI submits a plan",
        0,
        "",
        "The guard lets it through. The plan waits for the coordinator.",
        "The function is in the AI app, with its own checks.",
    ),
    (
        "The AI tries to approve it",
        0,
        "PERSON_NEEDED",
        "The guard refuses. Only the coordinator can approve.",
        "The AI app would need its own check to refuse this.",
    ),
    (
        "You approve it",
        1,
        "",
        "The same guard lets you through. The plan is approved.",
        "The page cannot use functions in the AI app. It would need its own way in and its own checks.",
    ),
    (
        "An observer tries to move a crew",
        2,
        "READ_ONLY",
        "The guard refuses. An observer can only read.",
        "The observer page would also need its own way in and a third set of checks.",
    ),
)


def wiring(mcp: bool, who: int, refused: bool, says: str) -> str:
    """Three users on the left. With MCP they meet at one guard, without it each has a way of its own. A dot walks the way of the call."""
    rows = [16 + 92 * n for n in range(3)]
    mid = [y + 29 for y in rows]
    if mcp:
        checks, tools = [(196, 72, 104, 130, "Guard", "who can do what")], [(352, 90, 108, 94, "Tools", "one set for all")]
        ins = [((132, mid[0]), (248, mid[0]), (248, 72)), ((132, mid[1]), (196, mid[1])), ((132, mid[2]), (248, mid[2]), (248, 202))]
        outs = [((300, mid[1]), (352, mid[1]))] * 3
    else:
        checks = [(178, y, 104, 58, "Checks", "its own checks") for y in rows]
        tools = [(326, y, 136, 58, "Functions", own) for y, own in zip(rows, OWN, strict=True)]
        ins, outs = [((132, y), (178, y)) for y in mid], [((282, y), (326, y)) for y in mid]
    at = 0 if mcp else who
    lines = [way(w, False) for n, w in enumerate(ins) if n != who] + [way(w, False) for n, w in enumerate(outs) if n != at]
    lines += [way(outs[at], not refused, dashed=refused), way(ins[who], True)]
    boxes = [box(4, y, 128, 58, *USERS[n], n == who) for n, y in enumerate(rows)]
    boxes += [box(*b, n == at) for n, b in enumerate(checks)] + [box(*b, n == at and not refused) for n, b in enumerate(tools)]
    walk = " L".join(f"{x} {y}" for x, y in (*ins[who], *(() if refused else outs[at])))
    (x0, y), (x1, _) = outs[at]
    x = (x0 + x1) / 2 - 4
    end = (
        f'<circle cx="{x:g}" cy="{y}" r="13" fill="{INK}"/><path d="M{x - 5:g} {y - 5} l10 10 m0 -10 l-10 10" stroke="{PAPER}" stroke-width="3"/>'
        if refused
        else ""
    )
    dot = f'<circle class="walker" r="8" fill="{PAPER}" stroke="{INK}" stroke-width="3" style="offset-path:path(\'M{walk}\')"/>'
    return drawing(274, says, f'{"".join(lines)}{"".join(boxes)}<g class="arrived">{end}</g>{dot}')


def mcp() -> None:
    with Div(css_class="{{ how_play == 'case' ? 'show' : 'still' }}"), Grid(columns={"default": 1, "lg": 2}, gap=6):
        with Column(gap=4, css_class="min-w-0"):
            with RadioGroup(name="how_case", value="case1", css_class="choices short", aria_label="Why MCP", on_change=stop("case")):
                for n, (title, *_) in enumerate(CASES, 1):
                    Radio(option=f"case{n}", label=f"{n}. {title}")
            play("case", "how_case", len(CASES), 3200, word="case")
        with Tabs(name="how_way", value="mcp", css_class="moments min-w-0"):
            for value, name in (("mcp", "With MCP"), ("native", "Native tool calling alone")):
                with Tab(name, value=value), Pages(name="how_case", value="case1"):
                    for n, (title, who, code, with_mcp, native) in enumerate(CASES, 1):
                        text = with_mcp if value == "mcp" else native
                        with Page(title, value=f"case{n}"), Column(gap=3):
                            Svg(wiring(value == "mcp", who, bool(code), f"{name}. {title}. {text}"))
                            with Row(gap=2, align="center", css_class="now min-h-16 flex-wrap"):
                                Text(text)
                                if code and value == "mcp":
                                    Text(code, css_class="font-mono text-sm")
    facts(
        ("shield-check", "One set of rules", "The AI and both pages use the same guard."),
        ("key-round", "Different rights", "Each connection has its own key: read, change, or approve."),
        ("layout-dashboard", "More than text", "A tool can return a full page, such as the dashboard."),
    )
    Muted(
        "The AI still uses native tool calling to request a tool. MCP changes where the tools live: on one server all three share. "
        "You could build a shared server yourself, but MCP is a standard way to do it. "
        "For one app with one user, native tool calling alone is simpler."
    )


# ---------- why not every tool at once ----------
def savings(tokens: tuple[int, int]) -> None:
    with Card(css_class="grows"):
        with CardHeader():
            CardTitle(f"{1 - tokens[0] / tokens[1]:.0%} fewer tokens read")
            Muted("Same request, run once each way. This is a single comparison, not a statistic.")
        with CardContent(), Column(gap=3):
            for label, n in zip(("With the search", "All tools at once"), tokens, strict=True):
                with Row(gap=3, align="center"):
                    Text(label, css_class="w-36 shrink-0")
                    Progress(
                        value=f"{{{{ how_bars ? {n} : 0 }}}}",
                        max=max(tokens),
                        size="lg",
                        css_class="flex-1",
                        aria_label=f"{label}: {n:,} tokens",
                    )
                    Text(f"{n:,}", css_class="w-16 text-right font-semibold")


def play_moments(last: int) -> None:
    again = (SetState("how_bars", False), SetInterval(400, count=1, on_complete=SetState("how_bars", True)))
    play("moment", "how_moment", last, 2600, again, "moment")


# ---------- why Prefab: the page shows the source of these four functions beside what they make ----------
limit = Rx("how_limit")
flow = ChartSeries(data_key="flow", label="% of high", color=WATER)
high = ChartSeries(data_key="high", label="High from here", color=AMBER)


def place(river: dict) -> None:
    Heading(river["place"], level=3)


def chart(river: dict) -> None:
    LineChart(data=river["days"], series=[flow, high], x_axis="day", height=170, aria_label=river["about"])


def slider(river: dict) -> None:
    Text(f"What if High started at {limit}%?")
    Slider(name="how_limit", min=90, max=115, step=1, value=100, aria_label="Where High starts (%)")


def label(river: dict) -> None:
    with If(limit <= river["now"]):
        Badge("High", variant="warning")
    with Else():
        Badge("Watch", variant="info")


PARTS = (("The place", place), ("The chart", chart), ("The slider", slider), ("The label", label))


def body(part) -> str:
    """The lines inside a function, as they stand in this file."""
    return dedent(getsource(part).split("\n", 1)[1]).strip()


def prefab(river: dict) -> None:
    with Grid(columns={"default": 1, "lg": 2}, gap=6, css_class="{{ how_play == 'part' ? 'show' : '' }}"):
        with Column(gap=3, css_class="min-w-0"):
            Text("The Python", css_class="font-semibold")
            for n, (title, part) in enumerate(PARTS, 1):
                with Div(css_class=f"{{{{ how_part == {n} ? 'piece now' : 'piece' }}}}"):
                    Text(title, css_class="text-sm font-semibold")
                    Code(body(part), language="python")
        with Column(gap=3, css_class="min-w-0"):
            Text("What it makes", css_class="font-semibold")
            with Card(), CardContent(), Column(gap=4, css_class="min-h-80"):
                for n, (_, part) in enumerate(PARTS, 1):
                    with If(f"how_part >= {n}"), Column(gap=2, css_class="appears"):
                        part(river)
            play("part", "how_part", len(PARTS) + 1, 2200)
    facts(
        ("list-checks", "The AI chooses the panels", "It sends a headline and a list of names. Prefab draws the rest."),
        ("zap", "Page responds instantly", "The slider needs no call to the AI or server."),
        ("code", "Only Python", "No panel needs its own JavaScript. Only the small host page uses any."),
    )
