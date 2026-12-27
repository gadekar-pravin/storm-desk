"""The page "How it works". What it shows from a run comes from the saved logs, not from this file: the calls, the groups of tools and the refusal."""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import cache
from html import escape
from pathlib import Path

from prefab_ui.actions import SetState
from prefab_ui.components import (
    Badge,
    Button,
    Card,
    CardContent,
    CardHeader,
    CardTitle,
    Column,
    Div,
    Grid,
    Heading,
    Icon,
    Muted,
    Page,
    Pages,
    Progress,
    Radio,
    RadioGroup,
    Row,
    Svg,
    Tab,
    Tabs,
    Text,
)

import stage
from theme import BLUE, DEEP, HAZE, INK, LINE, NARROW, PAPER, QUIET, WATER

HERE = Path(__file__).parent
ALWAYS = ("search_tools", "call_tool", "open_dashboard")
ALL = len(ALWAYS) + len(stage.PACK_OF)
REFUSED = HERE / "logs" / "step-0" / "4-refused-then-recovered.jsonl"  # an early server; the words of this refusal are still the same
COMPARED = HERE / "logs" / "step-7" / "compare.json"

# The moments of the flood, by the revision of the incident at which they begin. 0: no incident yet.
MOMENTS = {
    0: ("Start", "Only the first group is open. Everything else requires an incident."),
    1: ("Incident opened", "This is a flood, so the flood tools open. The earthquake tools stay closed."),
    2: ("Places ranked", "Now planning makes sense. One place cannot be judged, so the tools for missing evidence open too."),
    3: ("Plan saved", "The plan has no conflicts, so it can be submitted."),
    4: ("Next day", "The rivers rise and the plan breaks. The repair tools open, and the option to submit closes."),
    5: ("Repair saved", "There are two plans now, so they can be compared. The new plan has no conflicts and can be submitted."),
}

# The picture: each box with its place, and each arrow with its way. A step names what it lights up.
BOXES = {
    "you": (16, 14, 164, 54, "You", "the coordinator"),
    "dashboard": (276, 14, 164, 54, "Dashboard", "made with Prefab"),
    "ai": (16, 146, 164, 58, "Duty officer", "an AI, Gemini"),
    "search": (32, 292, 112, 58, "Search", "for tools"),
    "guard": (172, 292, 104, 58, "Guard", "checks calls"),
    "tools": (304, 292, 120, 58, "Tools", f"{len(stage.PACK_OF)} in {len(stage.PACKS)} groups"),
    "internet": (172, 436, 120, 58, "Internet", "or a recorded copy"),
    "file": (316, 436, 124, 58, "Incident file", "on this computer"),
}
ARROWS = {
    "ask": ((62, 68), (62, 146)),
    "query": ((172, 321), (144, 321)),
    "found": ((88, 292), (88, 204)),
    "call": ((180, 175), (204, 175), (204, 292)),
    "run": ((276, 321), (304, 321)),
    "fetch": ((336, 350), (336, 402), (232, 402), (232, 436)),
    "save": ((390, 350), (390, 436)),
    "draw": ((440, 465), (460, 465), (460, 41), (440, 41)),
    "see": ((276, 41), (180, 41)),
    "decide": ((140, 68), (140, 106), (246, 106), (246, 292)),
}


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def tool_of(e: dict) -> str:
    return e["args"].get("name", "") if e["tool"] == "call_tool" else e["tool"]


@cache
def story() -> dict | None:
    """What the page tells from the logs. Without them there is no page, and everything else works."""
    try:
        runs = [run for path in sorted((HERE / "replays").glob("run_*.jsonl")) if (run := read(path)) and "Kerala" in str(run[:4])]
        first = runs[0]
        received, moments, calls = {*ALWAYS}, {0: {"open": ["Start"], "received": {*ALWAYS}}}, {}
        for e in (e for run in runs for e in run):
            if e["event"] == "received":
                received |= {*e["tools"]}
            if e["event"] != "tool" or not e["ok"]:
                continue
            answer = json.loads(e["result"]) if e["result"].startswith("{") else {}
            calls.setdefault(tool_of(e), (e["args"].get("arguments", e["args"]), answer))
            groups = answer.get("open_packs") or [g for g, why in answer.get("packs", {}).items() if why.startswith("open")]
            if groups and answer["revision"] not in moments:
                moments[answer["revision"]] = {"open": groups, "received": {*received}}
        asked, opened, flow, plan = calls["search_tools"], calls["create_incident"], calls["get_river_flow"], calls["create_plan"]
        place = flow[1]["places"][0]
        crews = [f"{a['crew']} to {a['place']}" for a in plan[0]["actions"]]
        people = sum(a["people"] for a in plan[1]["plan"]["actions"])
        if flow[1]["data"] != "recorded copy":
            return None  # the text of that step says so
        example = [  # one for each step: what was called, and what came of it
            ("", first[0]["text"]),
            (f'search_tools("{asked[0]["query"]}")', "Found " + ", ".join(t["name"] for t in asked[1]["open_now"])),
            (
                f'create_incident("{opened[0]["place"]}", "{opened[0]["date"]}")',
                f"{opened[1]['incident_id']}, revision {opened[1]['revision']}",
            ),
            ("get_river_flow()", f"{place['place'].title()}: {place['flow']} m³/s. High level: {place['high_level']} m³/s."),
            (f"create_plan({', '.join(crews)})", f"{people} people moved (simulated), revision {plan[1]['revision']}"),
            ("open_dashboard()", calls["open_dashboard"][0]["headline"]),
            ("submit_plan()", calls["submit_plan"][1]["status"].capitalize().replace("nothing is", "Nothing is")),
        ]
        tried = next(e for e in read(REFUSED) if e["event"] == "tool" and not e["ok"])
        code, said = tried["result"].split(": ", 1)
        what, changed, then = said.split(". ", 2)
        tokens = {r["way"]: r["tokens in, all calls"] for r in json.loads(COMPARED.read_text(encoding="utf-8"))["runs"]}
        return {
            "id": opened[1]["incident_id"],
            "example": example,
            "moments": [moments[revision] for revision in MOMENTS],
            "refusal": {"tool": tool_of(tried), "code": code, "parts": (f"{what}.", f"{changed}.", then)},
            "tokens": (int(tokens["search"]), int(tokens["up-front"])),
        }
    except (OSError, ValueError, LookupError, TypeError, AttributeError, StopIteration):
        return None


STEPS = (  # what stands in the list, what it says, and what lights up in the picture
    (
        "You describe a disaster",
        "One sentence is enough. The page sends your description to the duty officer, an AI.",
        "you ask ai",
    ),
    (
        "The AI searches for a tool",
        "It starts with only 3 tools. One is a search tool that finds the others.",
        "ai call guard query search found",
    ),
    (
        "The server checks the call and saves",
        "A guard checks who is asking, whether the tool is open, and whether the incident has changed. Only then does the tool run. Here, it creates the incident file on this computer.",
        "ai call guard run tools save file",
    ),
    (
        "A tool gathers the evidence",
        "River levels come from Open-Meteo, and earthquake data comes from USGS. If a source does not respond, a recorded copy is used and the page says so. This run was started with recorded copies, so it did not contact the sources.",
        "ai call guard run tools fetch internet",
    ),
    (
        "The AI saves a plan",
        "The AI decides where each crew goes. The tool calculates how many people that moves and checks the plan.",
        "ai call guard run tools save file",
    ),
    (
        "The AI opens the dashboard",
        "It writes the headline and chooses which panels to show. The numbers in those panels come from the incident file, not from the AI.",
        "ai call guard run tools file draw dashboard see you",
    ),
    (
        "The coordinator decides",
        "The AI can submit a plan, but it cannot approve one. If the plan or its evidence changes, the approval no longer counts.",
        "ai call you decide guard run tools save file",
    ),
)


def picture(lit: set[str], says: str) -> str:
    """The way of a request. What belongs to the step is blue, the rest stays in sight."""

    def way(points: tuple, on: bool) -> str:
        (x0, y0), (x, y) = points[-2:]
        dx, dy = (x > x0) - (x < x0), (y > y0) - (y < y0)
        line = " L".join(f"{a} {b}" for a, b in (*points[:-1], (x - 9 * dx, y - 9 * dy)))
        head = f"M{x} {y} L{x - 11 * dx - 6 * dy} {y - 11 * dy - 6 * dx} L{x - 11 * dx + 6 * dy} {y - 11 * dy + 6 * dx} Z"
        colour = BLUE if on else LINE
        return f'<path d="M{line}" fill="none" stroke="{colour}" stroke-width="{4 if on else 2}"/><path d="{head}" fill="{colour}"/>'

    def box(x: int, y: int, wide: int, high: int, name: str, more: str, on: bool) -> str:
        fill, ink, small = (BLUE, PAPER, PAPER) if on else (PAPER, INK, QUIET)
        return (
            f'<rect x="{x}" y="{y}" width="{wide}" height="{high}" fill="{fill}" stroke="{BLUE if on else WATER}" stroke-width="1.5"/>'
            f'<g text-anchor="middle"><text x="{x + wide / 2}" y="{y + 25}" font-size="18" fill="{ink}">{name}</text>'
            f'<text x="{x + wide / 2}" y="{y + 44}" font-size="14.5" fill="{small}">{more}</text></g>'
        )

    ways = [way(points, on) for on in (False, True) for name, points in ARROWS.items() if (name in lit) is on]
    return (
        f'<svg viewBox="0 0 470 506" role="img" aria-label="{escape(says)}" style="display:block;width:100%;height:auto;font:600 18px {NARROW.replace(chr(34), "")}">'
        f'<rect x="16" y="256" width="424" height="110" fill="{HAZE}"/><text x="428" y="279" text-anchor="end" font-size="15" fill="{DEEP}">MCP server</text>'
        f"{''.join(ways)}{''.join(box(*b, name in lit) for name, b in BOXES.items())}</svg>"
    )


def steps(example: list[tuple[str, str]]) -> None:
    """The list and the picture share one choice."""
    with Div(css_class="grid grid-cols-1 gap-6 lg:grid-cols-2 lg:grid-rows-[auto_1fr]"):
        with (
            Div(css_class="min-w-0 lg:col-start-2 lg:row-start-1 lg:row-span-2"),
            Pages(name="how_step", value="1"),
        ):
            for n, (title, _, lit) in enumerate(STEPS, 1):
                names = [BOXES[b][4] for b in lit.split() if b in BOXES]
                with Page(title, value=str(n)):
                    Svg(picture({*lit.split()}, f"Step {n}, {title}. Parts at work: {', '.join(names)}."))
        with Div(css_class="min-w-0 lg:col-start-1 lg:row-start-2"), Pages(name="how_step", value="1"):
            for n, ((title, text, _), (call, said)) in enumerate(zip(STEPS, example, strict=True), 1):
                with Page(title, value=str(n)), Column(gap=3):
                    Text(title, css_class="text-lg font-semibold lg:hidden")
                    Text(text)
                    with Column(gap=1, css_class="bg-muted px-3 py-2"):
                        Text(
                            "From the next day of the saved run" if n == len(STEPS) else "From the saved run",
                            css_class="text-sm font-semibold",
                        )
                        if call:
                            Text(call, css_class="break-words font-mono text-sm")
                        Text(said, css_class="break-words")
                    last = n == len(STEPS)
                    Button(
                        "Start again" if last else "Next step",
                        variant="outline" if last else "default",
                        css_class="self-start",
                        on_click=SetState("how_step", "1" if last else str(n + 1)),
                    )
        with (
            Div(css_class="min-w-0 lg:col-start-1 lg:row-start-1"),
            RadioGroup(name="how_step", value="1", css_class="choices short", aria_label="Steps of the request"),
        ):
            for n, (title, *_) in enumerate(STEPS, 1):
                Radio(option=str(n), label=f"{n}. {title}")


def moments(seen: list[dict]) -> None:
    """All tools at each moment: which groups are open, and what the AI has received so far."""
    with Tabs(name="how_moment", value="0", css_class="moments"):
        before: list[str] = []
        for n, ((title, text), now) in enumerate(zip(MOMENTS.values(), seen, strict=True)):
            with Tab(title, value=str(n)), Column(gap=4):
                Text(text, css_class="text-lg")
                with Row(gap=3, align="center", css_class="flex-wrap"):
                    Text(f"{len(now['received'])} of {ALL} tools received", css_class="font-semibold")
                    Progress(
                        value=len(now["received"]), max=ALL, size="lg", css_class="min-w-40 flex-1", aria_label=f"Tools received: {title}"
                    )
                with Row(gap=2, align="center", css_class="flex-wrap"):
                    Text("Always visible:", css_class="font-semibold")
                    for tool in ALWAYS:
                        Text(tool, css_class="chip received")
                with Grid(columns={"default": 1, "sm": 2, "lg": 3}, gap=3):
                    for group, tools in stage.PACKS.items():
                        is_open = group in now["open"]
                        with Column(gap=2, css_class="pack" if is_open else "pack closed"):
                            with Row(gap=2, align="center", justify="between"):
                                Text(group, css_class="font-semibold")
                                if n and is_open and group not in before:
                                    Badge("New", variant="info")
                                elif not is_open and group in before:
                                    Badge("Closed again", variant="outline")
                            with Row(gap=1, css_class="flex-wrap"):
                                for tool in tools:
                                    Text(
                                        tool, css_class=f"chip {'received' if tool in now['received'] else 'open' if is_open else 'closed'}"
                                    )
                with Row(gap=4, align="center", css_class="flex-wrap text-sm"):
                    for state, words in (("received", "received by the AI"), ("open", "open, not yet received"), ("closed", "closed")):
                        with Row(gap=2, align="center"):
                            Div(css_class=f"chip sample {state}")
                            Text(words)
            before = now["open"]
    Muted("In the earthquake run, the earthquake tools open instead, and there is no planning.")


def savings(tokens: tuple[int, int]) -> None:
    with Card():
        with CardHeader():
            CardTitle("What the search saves")
            Muted("Tokens read for the same request, comparing one run each way. This is a single comparison, not a statistic.")
        with CardContent(), Column(gap=3):
            for label, n in zip(("With the search", "All tools at once"), tokens, strict=True):
                with Row(gap=3, align="center"):
                    Text(label, css_class="w-36 shrink-0")
                    Progress(value=n, max=max(tokens), size="lg", css_class="flex-1", aria_label=f"{label}: {n:,} tokens")
                    Text(f"{n:,}", css_class="w-16 text-right font-semibold")


def honest() -> None:
    with Grid(columns={"default": 1, "md": 3}, gap=6):
        for icon, title, texts in (
            (
                "globe",
                "Real",
                (
                    "River levels and rain from Open-Meteo. They come from a model, not a gauge.",
                    "Earthquakes, shaking, and an estimate of how many people felt it, from USGS.",
                ),
            ),
            (
                "users",
                "Simulated",
                (
                    "Crews, shelters, and how many people need to move.",
                    "What counts as a high river level is our own definition: a level exceeded on 1% of days.",
                ),
            ),
            (
                "shield-check",
                "Needs the coordinator",
                (
                    "Approving a plan, deleting an incident, and moving to the next day.",
                    "The AI can request the first two. It cannot do any of the three.",
                ),
            ),
        ):
            with Card(), CardContent(), Column(gap=3):
                with Row(gap=2, align="center"):
                    Icon(icon, css_class="text-primary")
                    Heading(title, level=3, css_class="narrow text-xl")
                for text in texts:
                    Text(text)


def refusal(r: dict) -> None:
    with Card(), CardContent(), Column(gap=4):
        with Row(gap=3, align="center"):
            with Div(css_class="tick no"):
                Icon("x", size="sm")
            Text("The AI tried to save a plan", css_class="flex-1 text-base font-medium")
            Text(r["code"], css_class="break-all font-mono text-sm")
        with Column(gap=3, css_class="now"):
            for label, text in zip(("What happened", "Did anything change?", "What to do next"), r["parts"], strict=True):
                with Div(css_class="grid grid-cols-1 gap-x-4 sm:grid-cols-[10rem_minmax(0,1fr)]"):
                    Text(label, css_class="font-semibold")
                    Text(text)
        with Row(gap=3, align="center"):
            with Div(css_class="tick"):
                Icon("check", size="sm")
            Text("The AI read the incident again and saved the plan", css_class="text-base font-medium")


def part(title: str, text: str = "") -> None:
    with Column(gap=1):
        Heading(title, level=2, css_class="text-2xl")
        if text:
            Text(text)


def page(watch: Callable[[str], object] | None) -> None:
    """The whole page. It is a part of the frame, so it opens at once and nothing goes on without it."""
    told = story()
    with Column(gap=8, css_class="mx-auto w-full max-w-5xl lg:pt-4"):
        with Column(gap=3):
            Heading("How Storm Desk works", level=2, css_class="text-4xl leading-tight")
            Text(
                "You describe a disaster. An AI finds the right tools, gathers real evidence, and writes a plan. You make the decisions.",
                css_class="text-lg",
            )
            if watch:
                watch(told["id"])
        with Column(gap=4):
            part("One exercise, step by step", "This is a real run with Gemini. Click a step to see it in the picture.")
            steps(told["example"])
        with Column(gap=4):
            part(
                "Tools open when needed",
                f"The AI does not see all {ALL} tools at once. Which tool groups are open depends on the incident. Click a moment in the same run.",
            )
            moments(told["moments"])
            savings(told["tokens"])
        with Column(gap=4):
            part("What is real and what is not")
            honest()
        with Column(gap=4):
            part(
                "When something goes wrong",
                "When a tool refuses a request, it explains what happened, whether anything changed, and what to do next. This happened in a real run with an early version:",
            )
            refusal(told["refusal"])
