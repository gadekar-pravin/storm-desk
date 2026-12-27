"""The Prefab parts of the page: the frame, the dashboard, and one place in detail. The colours are in theme.py, the map is in maps.py."""

from __future__ import annotations

import re
from base64 import b64encode
from datetime import datetime
from functools import cache

from prefab_ui.actions import Focus, OpenLink, SetInterval, SetState, ShowToast
from prefab_ui.actions.mcp import CallTool, SendMessage, UpdateContext
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Accordion,
    AccordionItem,
    Alert,
    AlertDescription,
    AlertTitle,
    Badge,
    Button,
    Card,
    CardContent,
    CardHeader,
    CardTitle,
    Column,
    DataTable,
    DataTableColumn,
    Dialog,
    Div,
    Form,
    Grid,
    Heading,
    Image,
    Input,
    Loader,
    Metric,
    Muted,
    Page,
    Pages,
    Progress,
    Radio,
    RadioGroup,
    Row,
    Select,
    SelectOption,
    Slider,
    Slot,
    Svg,
    Tab,
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
    Tabs,
    Text,
)
from prefab_ui.components.base import defer
from prefab_ui.components.charts import BarChart, ChartSeries, LineChart, Sparkline
from prefab_ui.components.control_flow import Elif, Else, ForEach, If
from prefab_ui.rx import auto_name_namespace

import calls
import evidence
import how
import maps
import planning
import stage
from theme import AMBER, BLUE, DANGER, INK, PAPER, PLANS, QUIET, THEME, TO_MOVE, WATER, stroke

SAY = ShowToast("{{ $error }}", variant="error")
LEVELS = {
    "extreme": "destructive",
    "severe": "destructive",
    "high": "warning",
    "very strong": "warning",
    "watch": "info",
    "normal": "secondary",
}
FAST = 6  # times the speed of a saved run
VIDEO = "https://youtu.be/petI7vBV7f8"
# What the copy on the web says instead: there the tools do not run again, and most changes are not possible.
RECORDED = "This is a recorded demo of Storm Desk. Each scenario plays a real run with Gemini, including its tool calls and dashboard. You can look around, go to the next day, and approve or decline the plan. To make other changes, run Storm Desk on your own computer."
FILM = "This recording shows a real run with Gemini. The dashboard appears as soon as the duty officer opens it."
FULL_APP = "This page describes the full app, which runs on your own computer with a live AI. This website shows a recording of it."
DECIDED = "Ends with your decision"
THE_END = "The saved run ends here. If a plan is waiting for approval, you can still approve or decline it."
BUSY = "{{ desk.running || moving }}"


def plain(value):
    """Prefab calculates what stands in double braces. Text from the AI, the user or a source is only ever text."""
    if isinstance(value, dict):
        return {plain(k): plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return re.sub(r"\{(?=\{)", "{ ", value) if isinstance(value, str) else value


def name(place: str) -> str:
    return place.replace("-", " ").title()


def say(text: str, *more: str) -> str:
    """A sentence from the checks for people: names instead of ids, and a capital letter."""
    ids = {x["id"] for s in evidence.SCENARIOS.values() for kind in ("places", "crews") for x in s.get(kind, [])} | {*more}
    text = re.sub(r"[a-z][a-z0-9-]+", lambda m: name(m[0]) if m[0] in ids else m[0], text)
    return text[:1].upper() + text[1:]


def own(what: str, *of) -> str:
    """The name of something on the page that belongs to one incident, or to one revision of it. Prefab keeps a value under its name for as
    long as the page is open, so a shared name would carry an old choice into another incident."""
    return re.sub(r"\W", "_", "_".join(map(str, (what, *of))))


def look() -> SetInterval:
    """Ask for news every second. The slots are filled again only when something changed, and never with an answer older than the last one.
    What the user types lives outside the slots. The detail belongs to one incident and closes with it."""
    newer = "$result.desk && $result.desk.event > desk.event"
    other = f"({newer} && $result.desk.incident_id != desk.incident_id)"
    return SetInterval(
        1000,
        while_="{{ true }}",
        on_tick=CallTool(
            "poll_desk",
            arguments={"seen": "{{ desk.event }}", "item": "{{ item }}"},
            on_error=SetState("lost", True),
            on_success=[
                SetState(
                    "detail", f"{{{{ {other} ? null : ({newer} && $result.item && $result.item == item ? $result.detail : detail) }}}}"
                ),
                SetState("item", f"{{{{ {other} ? '' : item }}}}"),
                SetState("limit", f"{{{{ {newer} && $result.desk.clock != desk.clock || {other} ? 100 : limit }}}}"),
                SetState("main", f"{{{{ {newer} ? $result.main : main }}}}"),
                SetState("desk", f"{{{{ {newer} ? $result.desk : desk }}}}"),
                SetState("lost", False),
            ],
        ),
    )


def frame(coordinator: bool, films: dict[str, str] | None = None) -> PrefabApp:
    """The page that is opened once and never loaded again. `films`: for the copy on the web (publish.py), the saved run of each scenario."""
    state = {
        "desk": {
            "event": -1,
            "incident_id": None,
            "clock": "",
            "messages": [],
            "log": [],
            "more_calls": 0,
            "last_call": 0,
            "last_work": 0,
            "work": [],
            "where": "",
            "running": False,
            "ai": True,
            "saved": [],
            "damaged": [],
            "replay": None,
            "replays": [],
            "received": 3,
            "packs": {"open": [], "closed": []},
        },
        "main": None,
        "detail": None,
        "item": "",
        "words": "",
        "pack": "",
        "limit": 100,
        "moving": False,
        "lost": False,
        "call": None,
        "call_about": {"title": "", "tool": ""},
        "call_open": False,
        "call_json": False,
        "how": False,
        "how_step": "1",
        **how.why.STATE,
    }
    with PrefabApp(title="Storm Desk", state=state, on_mount=look(), theme=THEME) as app:
        with Column(gap=5, css_class="px-4 pb-8 sm:px-8"):
            with Row(gap=4, align="center", css_class="bar flex-wrap"):
                Heading("Storm Desk", level=1, css_class="whitespace-nowrap text-2xl")
                Text("Training exercise. Not an official warning, and not a judgement of the real response.", css_class="flex-1 basis-80")
                with If("desk.replay"):
                    Badge("Replay of a run from {{ desk.replay.day }}", variant="info")
                Text("Coordinator" if coordinator else "Observer, read-only", css_class="font-medium")
                if how.story():
                    Button(
                        "{{ how ? 'Back to the exercise' : 'How it works' }}",
                        variant="outline",
                        size="sm",
                        on_click=SetState("how", "{{ !how }}"),
                    )
                if coordinator:
                    with If("how"):
                        pass
                    with Elif("desk.replay"):
                        Button("Close replay", variant="outline", size="sm", disabled=BUSY, on_click=open_incident(None))
                    with Elif("desk.incident_id"):
                        Button("All incidents", variant="outline", size="sm", disabled=BUSY, on_click=open_incident(None))
                with If("lost"):
                    Badge("Connection lost, trying again", variant="destructive")
            calls.window()
            if how.story():
                with If("how"):
                    how.page(watch if coordinator else None, FULL_APP if films else "")
            with If("!how"), Div(css_class="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_300px]"):
                with Column(gap=4, css_class="min-w-0"):
                    with If("!main"):
                        welcome(coordinator, films)
                    Slot("main")
                with Column(gap=3, css_class="min-w-0 lg:sticky lg:top-4 lg:self-start lg:max-h-screen lg:overflow-y-auto p-px"):
                    # Beside the tables, so that a click never moves them. On a narrow screen it comes up from the bottom, where it is seen.
                    with If("detail"), Div(css_class="sheet"):
                        Slot("detail")
                    side(coordinator, films is not None)
    return app


KERALA, NEPAL = (evidence.SCENARIOS[x]["request"] for x in ("kerala-2018", "nepal-2015"))

ENDS = {"flood": "Ends with a draft plan", "earthquake": "Ends with where to look first"}


@cache
def picture(scenario_id: str) -> str | None:
    """The illustration of a scenario, inside the page: the app may not load anything from outside."""
    file = evidence.sources.HERE / "scenarios" / f"{scenario_id}.webp"
    return "data:image/webp;base64," + b64encode(file.read_bytes()).decode() if file.is_file() else None


def request_box(css_class: str = "", example: str = "Ask the duty officer", box: str | None = None) -> None:
    """A form, so that the Enter key sends too. It never stands on the page twice."""
    with (
        Form(gap=2, on_submit=SendMessage("{{ words }}", on_success=SetState("words", ""), on_error=SAY)),
        Row(gap=2, align="stretch"),
    ):
        Input(
            id=box,
            name="words",
            placeholder=example,
            aria_label="Your request to the duty officer",
            max_length=500,
            css_class=f"h-10 min-w-0 flex-1 {css_class}",
        )
        Button("Send", button_type="submit", css_class="h-10", disabled="{{ !words || desk.running || moving }}")


def play(replay: str, about: str = "") -> None:
    """The two buttons that start a saved run."""
    for label, fast in (("Play", False), (f"Play {FAST}× faster", True)):
        Button(
            label,
            aria_label=f"{label}: {about}" if about else None,
            variant="outline",
            size="sm",
            disabled=BUSY,
            on_click=CallTool("start_replay", arguments={"replay": replay, "fast": fast}, on_error=SAY),
        )


def scenario(scenario_id: str, s: dict, film: str | None = None) -> None:
    """One card of the start page. It fills the request box, so that the user sees what the duty officer will read, or it plays a recording."""
    where, _, asks = s["request"].partition(": ")
    if not asks:  # a new file without "place, date: text"
        where, asks = s["says"], s["request"]
    with Card():
        if image := picture(scenario_id):
            Image(src=image, alt="", css_class="scene")
        with CardContent(css_class="flex flex-1 flex-col"), Column(gap=3, css_class="flex-1"):
            with Row(gap=2, align="center", justify="between", css_class="flex-wrap"):
                Text(s["hazard"].capitalize(), css_class="font-semibold")
                Muted(DECIDED if film and s["hazard"] == "flood" else ENDS[s["hazard"]])
            Heading(where, level=3, css_class="narrow text-2xl")
            Text(asks[:1].upper() + asks[1:], css_class="flex-1")
            if film:
                with Row(gap=3):
                    play(film, where)
                return
            Button(
                f"Try the {s['hazard']}",
                aria_label=f"Try the {s['hazard']}: {where}",
                variant="outline",
                css_class="self-start",
                on_click=[SetState("words", s["request"]), Focus("request")],  # on a phone the box is out of sight
            )


def your_own() -> None:
    """How another disaster gets onto this page. README.md has the steps."""
    with Card():
        with CardHeader():
            CardTitle("Add your own scenario")
        with CardContent(), Column(gap=4):
            Text(
                "Storm Desk also works with other past floods or earthquakes if the evidence for them is available. Each scenario is a single file in the scenarios folder. Add the file, restart Storm Desk, and the scenario appears on this page."
            )
            with Grid(columns={"default": 1, "md": 2}, gap=6):
                with Column(gap=1):
                    Text("For an earthquake", css_class="font-semibold")
                    Text(
                        "Include the place, date, USGS number, and link to the USGS impact file. An earthquake scenario ends with where to look first, without crews or a plan."
                    )
                with Column(gap=1):
                    Text("For a flood", css_class="font-semibold")
                    Text(
                        "Include the places with their coordinates, a coastline for the map, and simulated people, crews, and shelters. A script calculates the high river levels from Open-Meteo. The map can only show a coast in the west."
                    )
            Muted("A new type of disaster, such as a cyclone, requires new tools first. The README explains each step.")


def recorded(films: dict[str, str]) -> None:
    """The start page of the copy on the web. It has no duty officer and no server, so it offers only what was recorded."""
    with Column(gap=3):
        Heading("Choose a saved run", level=2, css_class="text-4xl leading-tight")
        Text(RECORDED, css_class="text-lg")
        with Row(gap=3, align="center", css_class="flex-wrap"):
            Button("Watch the video (5 min)", variant="outline", on_click=OpenLink(VIDEO))
            Muted(VIDEO.removeprefix("https://"))  # Prefab says nothing if the browser blocks the new tab, so the address can be copied
    with Column(gap=2):
        with Grid(columns={"default": 1, "md": 2}, gap=6):
            for scenario_id, film in films.items():
                scenario(scenario_id, evidence.SCENARIOS[scenario_id], film)
        Muted("The images are illustrations created with Gemini.")


def welcome(coordinator: bool, films: dict[str, str] | None = None) -> None:
    """What stands here while no incident is open: how to begin, and what is already saved."""
    with If("desk.incident_id"), Card(), CardContent():
        Muted("The dashboard is loading.")
    with Elif("desk.replay"), Column(gap=6, css_class="mx-auto w-full max-w-5xl lg:pt-8"):
        progress(films is not None)
    if films is not None:
        with Else(), Column(gap=8, css_class="mx-auto w-full max-w-5xl lg:pt-8"):
            recorded(films)
        return
    with Else(), Column(gap=8, css_class="mx-auto w-full max-w-5xl lg:pt-8"):
        with Column(gap=3):
            Heading("No incident is open", level=2, css_class="text-4xl leading-tight")
            Text(
                f"Choose one of the {len(evidence.SCENARIOS)} scenarios below, or describe one in your own words. If you use any other place or date, nothing is created, and the duty officer tells you which scenarios are available."
                if coordinator
                else "This page shows what the coordinator opens. You cannot make changes here.",
                css_class="text-lg",
            )
            if coordinator:  # beside a dashboard, the box stands under the conversation
                request_box("text-base", 'Example: "Kerala, 14 August 2018: the rivers are rising"', "request")
        if coordinator:
            with Column(gap=2):
                with Grid(columns={"default": 1, "md": 2}, gap=6):
                    for scenario_id, s in evidence.SCENARIOS.items():
                        scenario(scenario_id, s)
                Muted("The images are illustrations created with Gemini.")
            with If("desk.replays.length"), Card():
                with CardHeader():
                    CardTitle("Replay a saved run")
                    Muted("Replays without a new call to Gemini, so it also works without a key. Your saved incidents remain unchanged.")
                with CardContent(), Column(gap=3), ForEach("desk.replays"), Row(gap=3, align="center", css_class="flex-wrap"):
                    play("{{ $item.id }}")
                    Text("{{ $item.title }}, {{ $item.size }}, saved on {{ $item.day }}")
        with If("desk.saved.length"), Card():
            with CardHeader():
                CardTitle("Saved incidents")
            with CardContent(), Column(gap=3), ForEach("desk.saved"), Row(gap=3, align="center"):
                if coordinator:
                    Button("Open", variant="outline", size="sm", disabled=BUSY, on_click=open_incident("{{ $item.id }}"))
                Text("{{ $item.title }}, {{ $item.clock }}, revision {{ $item.revision }}")
        if coordinator:
            your_own()
        with ForEach("desk.damaged"):
            Muted("{{ $item }} cannot be read. It was left unchanged.")


def watch(replay: str) -> None:
    """Plays the run that the page "How it works" tells about, and goes to it."""
    Button(
        "Watch a saved run",
        css_class="self-start",
        disabled=BUSY,
        on_click=CallTool("start_replay", arguments={"replay": replay, "fast": True}, on_success=SetState("how", False), on_error=SAY),
    )


def ask(incident_id: str, text: str) -> CallTool:
    """A question to the duty officer from a button. It names its incident; what the user types goes through SendMessage."""
    return CallTool("ask", arguments={"incident_id": incident_id, "text": text}, on_error=SAY)


def open_incident(incident_id: str | None) -> CallTool:
    return CallTool("open_incident", arguments={"incident_id": incident_id}, on_error=SAY)


SQUARE = {  # an open group is filled, a closed one is not
    state: f'<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><rect x="1" y="1" width="10" height="10" fill="{fill}" stroke="{QUIET if state == "closed" else BLUE}" stroke-width="2"/></svg>'
    for state, fill in (("open", BLUE), ("closed", PAPER))
}


def progress(film: bool) -> None:
    """A run before its dashboard is there: how far it is, what was done, and what happens now."""
    with Column(gap=3):
        Heading(
            "{{ desk.replay.running ? 'Playing a saved run' : 'This replay has stopped' }}", level=2, css_class="text-4xl leading-tight"
        )
        with Row(gap=3, align="center"):
            Progress(
                value="{{ desk.replay.percent }}",
                size="lg",
                indicator_class="water",
                css_class="flex-1",
                aria_label="Saved run progress",
            )
            Text("Step {{ desk.replay.at }} of {{ desk.replay.of }}", css_class="whitespace-nowrap font-semibold")
        Text(
            FILM
            if film
            else "What the duty officer says comes from the saved run. The tools actually run again using recorded evidence. The dashboard appears as soon as the duty officer opens it."
        )
    with Column(gap=0, css_class="work"):
        with If("desk.work.length"):
            Muted("Click a step to see its parameters and result.", css_class="py-2")
        with ForEach("desk.work"), Row(gap=3, align="start", css_class="call border-b border-border py-2.5"):
            calls.mark("$item.ok")
            calls.named(SAY, work=True)
            Text("{{ $item.tool }}", css_class="hidden whitespace-nowrap font-mono text-xs text-muted-foreground sm:block")
            for kind in calls.KINDS:
                with If(f"$item.kind == '{kind}'"):
                    Text(kind, css_class=f"kind {kind.lower()}")
        with If("desk.replay.running"), Row(gap=3, align="center", css_class="now"):
            Loader(size="sm")
            Text("Deciding the next step", css_class="text-base font-semibold")


def rest_of_replay(film: bool) -> None:
    """Stands in the place of the request box: a replay continues with what was asked in the saved run, and with nothing else."""
    with If("!desk.running"), Column(gap=3, css_class="rest border-t border-border pt-3"):
        with If("desk.replay.next && desk.replay.clock"):
            Text("The saved run continues on the next day. Click Next day above the headline.")
        with Elif("desk.replay.next"):
            Text("Next request in the saved run", css_class="text-sm font-semibold")
            Text("{{ desk.replay.next }}", css_class="bg-muted px-3 py-2")
        with Elif("desk.replay.state == 'ended'"):
            Text(
                THE_END
                if film
                else "The saved run ends here. You can still approve, decline, or change the plan on this page. Nothing from the replay is saved."
            )
        with Else():
            Text("This replay cannot continue. Close it and start it again.")
        with If("desk.replay.next && !desk.replay.clock"):
            Button("Continue", css_class="self-start", disabled=BUSY, on_click=ask("{{ desk.incident_id }}", "{{ desk.replay.next }}"))


def side(coordinator: bool, film: bool = False) -> None:
    """What the AI said, what it did, and which tools it has."""
    with Card(), CardContent(), Tabs(name="side", value="talk"):
        with Tab("Duty officer", value="talk"), Column(gap=3):
            # A list of one part, turned around by the style: so it stays at its end when something is added, and is read from the start.
            with If("desk.messages.length"), Div(css_class="talk"), Column(gap=4):
                with ForEach("desk.messages"), Column(gap=1):
                    with If("$item.about"), Row(gap=2, align="center", css_class="rule pb-2"):
                        Text("{{ $item.about }}", css_class="text-sm font-semibold")
                    Text("{{ $item.who }}", css_class="text-sm font-semibold")
                    with If("$item.who == 'You'"):
                        Text("{{ $item.text }}", css_class="bg-muted px-3 py-2")
                    with Else():
                        Text("{{ $item.text }}")
            with If("desk.running"), Row(gap=2, align="center"):
                Badge("Working", variant="info")
                Button("Stop", variant="outline", size="sm", on_click=CallTool("stop_run", arguments={}, on_error=SAY))
            with If("!desk.ai && !desk.replay"):
                Text("There is no Gemini key, so the duty officer cannot answer. Everything else works.")
            if coordinator:
                with If("desk.replay"):
                    rest_of_replay(film)
                with Elif("desk.incident_id"):
                    request_box()
                with If("!desk.incident_id && !desk.messages.length" if not film else "false"):
                    Muted("Your questions and the duty officer's answers appear here.")
            else:
                with If("!desk.replay"):
                    request_box()
        with Tab("Tool log", value="log"), Column(gap=2):
            calls.log(SAY)
            calls.older()
        with Tab("Tools", value="tools"), Column(gap=4):
            with Column(gap=2):
                with Row(gap=2, align="baseline"):
                    Text("{{ desk.received }}", css_class="narrow text-4xl")
                    Text("of 28 tools received")
                Progress(value="{{ desk.received }}", max=28, size="lg", indicator_class="bg-primary", aria_label="Tools received")
                Muted("The duty officer started with 3 tools. It has to search for the rest, and it finds only what is open.")
            with Column(gap=2):
                Text("Always visible", css_class="font-semibold")
                with Row(gap=1, css_class="flex-wrap"):
                    for tool in ("search_tools", "call_tool", "open_dashboard"):
                        Badge(tool, variant="outline", css_class="font-mono")
            for state in ("open", "closed"):
                with If(f"desk.packs.{state}.length"), Column(gap=0):
                    Text(
                        f"{state.capitalize()}: {{{{ desk.packs.{state}.length }}}} group{{{{ desk.packs.{state}.length == 1 ? '' : 's' }}}}",
                        css_class="border-b border-foreground pb-1 font-semibold",
                    )
                    with ForEach(f"desk.packs.{state}"), Column(gap=0, css_class="border-b border-border py-1.5"):
                        with Row(gap=2, align="center"):
                            Svg(SQUARE[state], css_class="shrink-0")
                            Text("{{ $item.name }}", css_class="flex-1 font-semibold")
                            Button(
                                "{{ pack == $item.name ? 'Hide' : 'Show ' + $item.count }}",
                                variant="ghost",
                                size="sm",
                                on_click=SetState("pack", "{{ pack == $item.name ? '' : $item.name }}"),
                            )
                        Muted("{{ $item.why }}", css_class="pl-5")
                        with (
                            If("pack == $item.name"),
                            ForEach("$item.tools"),
                            Row(gap=2, align="center", justify="between", css_class="pl-5 pt-1"),
                        ):
                            Text("{{ $item.name }}", css_class="font-mono text-xs")
                            Muted("{{ $item.state }}", css_class="whitespace-nowrap")


def main_area(incident: dict, headline: str, order: list[str], coordinator: bool) -> PrefabApp:
    """What the AI chose to show. The headline is its own; every number comes from the file. A decision that waits always comes first."""
    i, r = plain(incident), incident["request"]
    waits, p = bool(r and r["status"] == "waiting"), stage.chosen(incident)
    # Three things never depend on the AI: a broken plan with its repairs, the plan that the user is asked about, and what cannot be judged.
    # Without a headline the user is at work on the plan, so it stays at the top.
    must = ["repair", "plan"] if p and (p["conflicts"] or not headline.strip()) else []
    order = [*must, *order, *(["plan", "places"] if p and waits else []), "gaps"]
    draw = {"numbers": numbers, "chart": chart, "places": places, "plan": plan, "repair": repair, "gaps": gaps}
    order = list(dict.fromkeys(order)) if i["evidence"] else []
    mapped, found = i["hazard"] == "flood" and bool(i["places"]), repairs(i)
    work = "repair" if "repair" in order and found else "plan" if "plan" in order else None
    beside = ["numbers", *([work] if work else [])] if mapped else []
    with auto_name_namespace("main"):
        with PrefabApp(css_class="p-0") as app:
            with Column(gap=6):
                # The map, with the numbers under it. Beside it the headline, and what the map shows: the repairs to choose from, or else the plan.
                with Div(css_class="grid grid-cols-1 gap-6 xl:grid-cols-2 xl:grid-rows-[auto_1fr]" if mapped else ""):
                    with Column(gap=4, css_class="min-w-0"):
                        title(i, headline, coordinator)
                        if waits:
                            decision(i, coordinator)
                        if not i["evidence"]:
                            Text("No evidence is saved yet, so nothing is judged.")
                    if mapped:
                        with Column(gap=4, css_class="min-w-0 xl:col-start-1 xl:row-start-1 xl:row-span-2"):
                            flood_map(i, found if work == "repair" else [])
                            if "numbers" in order:
                                if work == "repair":
                                    Text(f"Plan {p['id']}, as saved now:", css_class="font-medium")
                                numbers(i, coordinator)
                        if work:
                            with Div(css_class="min-w-0"):
                                draw[work](i, coordinator)
                pair = ["places", "chart"] if i["hazard"] == "earthquake" and {"places", "chart"} <= {*order} else []
                for panel in order:
                    if pair and panel == next(x for x in order if x in pair):  # the ranking beside the charts
                        with Div(css_class="grid grid-cols-1 gap-6 xl:grid-cols-2"):
                            for one in pair:
                                with Column(gap=6, css_class="min-w-0"):
                                    draw[one](i, coordinator)
                    elif panel not in [*beside, *pair]:
                        draw[panel](i, coordinator)
                if i["evidence"]:
                    sources(i)
    return app


def title(i: dict, headline: str, coordinator: bool) -> None:
    later, p = evidence.SCENARIOS[i["scenario"]]["next_clock"], stage.chosen(i)
    with Row(gap=3, align="center", css_class="flex-wrap"):
        Text(f"{i['title']}, {planning.day(i['clock'])} {i['clock'][:4]}, revision {i['revision']}", css_class="font-medium")
        if coordinator and later and i["clock"] != later:
            Button(
                "{{ moving ? 'Getting new evidence' : 'Next day' }}",
                variant="outline",
                size="sm",
                disabled=BUSY,
                on_click=next_day(i, later),
            )
    Heading(plain(headline) if headline.strip() else facts(i), level=2, css_class="text-3xl 2xl:text-4xl leading-tight text-balance")
    Text(f"Goal: {i['goal']}")
    if p and p["conflicts"]:
        Text(
            f"Plan {p['id']} no longer works. " + " ".join(f"{say(text)}." for text in p["conflicts"]),
            css_class="border-l-4 border-destructive pl-3 font-medium text-destructive",
        )


def flood_map(i: dict, found: list[dict]) -> None:
    """The choice beside it decides which of the ready drawings is on top. So a look costs nothing, as with the repairs themselves."""
    p = stage.chosen(i)
    with Column(gap=0, css_class="min-w-0 sea"):
        if found:
            with Pages(name=picked(i), value=first(i, found)):
                for o in found:
                    with Page(o["name"], value=o["option"]):
                        Svg(maps.draw(i, o["actions"]))
                        Text(
                            "This is the saved plan." if saved(i, o) else "Preview of the selected repair. Not saved.",
                            css_class="px-4 pt-3 text-sm font-semibold",
                        )
        else:
            Svg(maps.draw(i, p["actions"] if p else None))
        closed = planning.unsafe(i) & {h["id"] for h in evidence.SCENARIOS[i["scenario"]]["shelters"]}
        with Row(gap=4, css_class="flex-wrap gap-y-1 px-4 py-3 text-sm"):
            sign(f'<circle cx="8" cy="8" r="6" fill="{PAPER}" stroke="{INK}" stroke-width="2"/>', "People to move (simulated)")
            if p:
                sign(f'<circle cx="8" cy="8" r="7" fill="{DANGER}"/>', "Left behind")
            sign(f'<rect x="2" y="2" width="12" height="12" fill="{INK}"/>', "Shelter")
            if closed:
                sign(
                    f'<path d="M2 2 h12 v12 h-12 Z l12 12 m0 -12 l-12 12" fill="{PAPER}" stroke="{DANGER}" stroke-width="2"/>',
                    "Shelter in an Extreme area, not used by any repair" if found else "Shelter in an Extreme area",
                )
            if p:
                arrow = f'<path d="M0 6 h8 V2 L16 8 L8 14 V10 H0 Z" fill="{QUIET}"/>'
                sign(arrow, "Crew moving people to their shelter. Not the actual route.")
            Text("The coastline is a sketch.")


def sign(drawing: str, words: str, css_class: str = "") -> None:
    with Row(gap=2, align="center"):
        Svg(f'<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">{drawing}</svg>', css_class="shrink-0")
        Text(words, css_class=css_class)


def facts(i: dict) -> str:
    """The headline while the AI has not judged the newest state: only what the file says."""
    if not i["places"]:
        return "Nothing is judged yet"
    if i["hazard"] == "earthquake":
        return f"{len(i['places'])} places had very strong or severe shaking"
    n, p = sum(x["level"] in ("high", "extreme") for x in i["places"]), stage.chosen(i)
    says = f"{planning.day(i['clock'])}: {n} places are High or worse"
    if not p:
        return says
    n = len(p["conflicts"])
    now = {
        "Conflict": f"has {n} conflict{'s' * (n > 1)}",
        "Approved": "is approved",
        "Waiting for approval": "is waiting for approval",
        "Declined": "was declined",
    }
    return f"{says}. Plan {p['id']} {now.get(state_of(i)[0], 'is a draft')}"


def next_day(i: dict, later: str) -> list:
    then = "Check the plan, find ways to repair it, and recommend one." if i["plans"] else "Tell me what changed."
    return [
        SetState("moving", True),  # the new evidence can take some seconds
        CallTool(
            "advance_clock",
            arguments={"incident_id": i["id"], "base_revision": i["revision"]},
            on_success=[SetState("moving", False), ask(i["id"], f"The clock moved to {planning.day(later)}. {then}")],
            on_error=[SetState("moving", False), SAY],
        ),
    ]


def decision(i: dict, coordinator: bool) -> None:
    """Everything that the approval is about. The fingerprint that goes back proves which version was on the screen."""
    r, p = i["request"], stage.chosen(i)
    delete = r["kind"] == "delete"
    title = "Delete this incident?" if delete else f"Release plan {p['id']}, {p['name']}?"
    if not r["up_to_date"]:
        with Alert():
            AlertTitle("The request to delete this incident is out of date" if delete else "The submitted plan is out of date")
            again = "Request deletion again if you still want it." if delete else "Submit the plan again."
            AlertDescription(f"Something changed after the request, so it can no longer be approved. Nothing was done. {again}")
        return
    with Alert():
        AlertTitle(title)
        AlertDescription(
            "Waiting for the coordinator's decision. Nothing is deleted yet."
            if delete
            else "Waiting for the coordinator's decision. Nothing is released yet."
        )
        with Dialog(
            title=title, description=f"Reason given: {r['reason']}", name=own("ask", i["id"], i["revision"])
        ):  # any change closes it
            Button("Review and decide" if coordinator else "View", size="sm", css_class="mt-2")
            with Column(gap=3, css_class="scrolls max-h-[60vh] overflow-y-auto"):
                Muted(f"{i['title']}, {planning.day(i['clock'])} {i['clock'][:4]}, {i['id']}")
                Text(f"Goal: {i['goal']}")
                if delete:
                    Text("The incident and its evidence will be lost. This cannot be undone.")
                    for q in i["plans"]:
                        Text(f"• Also lost: plan {q['id']}, {q['name']}")
                else:
                    asked(i, p)
            if not coordinator:
                Muted("Only the coordinator can decide.")
                return
            shown = {"incident_id": i["id"], "request_id": r["id"], "fingerprint_shown": r["fingerprint"]}
            reason = own("reason", i["id"], i["revision"])
            Input(name=reason, placeholder="If you decline, why?", max_length=200)
            with Row(gap=2):
                Button(
                    "Delete permanently" if delete else "Approve",
                    variant="destructive" if delete else "default",
                    disabled=BUSY,
                    on_click=CallTool(
                        "decide",
                        arguments=shown | {"decision": "approve"},
                        on_success=ShowToast("Deleted" if delete else "Approved", variant="success"),
                        on_error=SAY,
                    ),
                )
                Button(
                    "Decline",
                    variant="outline",
                    disabled=BUSY,
                    on_click=CallTool(
                        "decide",
                        arguments=shown | {"decision": "decline", "reason": f"{{{{ {reason} || '' }}}}"},
                        on_success=ShowToast("Declined", variant="success"),
                        on_error=SAY,
                    ),
                )


def asked(i: dict, p: dict) -> None:
    """A release in full: what is accepted comes before what is done."""
    if behind := left_out(i, p["actions"]):
        Text("If you approve, you accept that people are left behind:", css_class="font-medium")
        for text in behind:
            Text(f"• {text}")
    for g in i["gaps"]:
        Text(f"• {name(g['place'])} cannot be judged. {reported(g)}")
    with Table():
        with TableHeader(), TableRow():
            for head in ("Place", "Level", "Moved (simulated)", "By"):
                TableHead(head)
        with TableBody():
            for x in i["places"]:
                there = [a for a in p["actions"] if a["place"] == x["id"]]
                with TableRow():
                    TableCell(name(x["id"]))
                    with TableCell():
                        Badge(x["level"].capitalize(), variant=LEVELS[x["level"]])
                    TableCell(f"{sum(a['people'] for a in there):,} of {x['to_move']:,}")
                    TableCell(
                        "; ".join(f"{name(a['crew'])}: {a['people']} to {name(a['shelter'])}" for a in there) or "nobody",
                        css_class="whitespace-normal",
                    )
    for text in p.get("idle", []):
        Muted(f"{say(text)}.")
    sources(i)


def reported(g: dict) -> str:
    r = g["report"]
    return f"Report from the {r['by']}, {planning.day(r['clock'])}: {r['text']}" if r else ""


def numbers(i: dict, _: bool) -> None:
    with Div(css_class="grid grid-cols-2 gap-x-4 gap-y-3" + (" sm:grid-cols-4" if i["hazard"] == "earthquake" else "")):
        if i["hazard"] == "earthquake":
            quakes, impact = i["evidence"]["quakes"], i["evidence"]["impact"]
            Metric(label="Magnitude", value=str(quakes["main"]["magnitude"]))
            Metric(label="Strongest shaking, out of 10", value=f"{impact['strongest_shaking']:g}")
            Metric(label=f"Later earthquakes, {least(i)} or more", value=str(len(quakes["others"])))
            strong = sum(x["people"] for x in impact["people_by_shaking"] if x["shaking"] >= 7)
            Metric(label="People in shaking 7 or more (estimate)", value=f"{strong / 1e6:.1f} million")
            return
        p = stage.chosen(i)
        Metric(label="Places High or worse", value=str(sum(x["level"] in ("high", "extreme") for x in i["places"])))
        achieved(i, p["actions"] if p else [])


def achieved(i: dict, actions: list[dict]) -> None:
    """What a set of tasks does for the people, as three numbers."""
    need = planning.needs(i)
    got, busy = planning.moved({"actions": actions}, need), {a["crew"] for a in actions if a["people"]}
    moved, total = sum(got.values()), sum(need.values())
    behind = sum(max(0, n - got[p]) for p, n in need.items())  # a plan of the day before may move more than have to
    with Column(gap=2):
        Metric(label="People moved (simulated)", value=f"{moved:,} of {total:,}")
        if actions and total:
            Progress(
                value=total - behind,
                max=total,
                css_class="behind",
                indicator_class="bg-primary",
                aria_label="People moved and people left behind",
            )
    Metric(label="Places left out", value=str(sum(n > 0 and not got[p] for p, n in need.items())))
    Metric(label="Free crews", value=str(len(planning.capacity(i["scenario"])) - len(busy)))


def chart(i: dict, _: bool) -> None:
    if i["hazard"] == "earthquake":
        return quake_charts(i)
    flows, high = i["evidence"]["flow"]["values"], {p["id"]: p["high"] for p in evidence.SCENARIOS[i["scenario"]]["places"]}
    share = {p["id"]: {d: round(100 * v / high[p["id"]]) for d, v in flows[p["id"]].items()} for p in i["places"]}
    top = max([160, *(v for days in share.values() for v in days.values())])
    first, last = (planning.day(d(flows[i["places"][0]["id"]])) for d in (min, max)) if i["places"] else ("", "")
    with Card():
        with CardHeader():
            CardTitle(f"How the rivers rose, {first} to {last}")
            Muted("Shown as % of each river's high level. The dark line shows where High starts.")
        with CardContent(), Column(gap=4):
            with Grid(columns={"default": 2, "md": 3, "xl": 5}, gap=6):
                for p in i["places"]:
                    with Column(gap=1, css_class="min-w-0"):
                        with Row(gap=2, align="center", justify="between"):
                            Text(name(p["id"]), css_class="font-semibold")
                            level(i, p)
                        Text(f"{p['percent']}%", css_class="narrow text-2xl")
                        LineChart(
                            aria_label=f"Daily river flow at {name(p['id'])}, as a percent of its high level",
                            # The last line is not drawn. It gives all charts the same height, so that they can be compared.
                            data=[
                                {"day": planning.day(d), "flow": v, "limit": "{{ limit }}", "top": top} for d, v in share[p["id"]].items()
                            ],
                            height=90,
                            series=[
                                ChartSeries(data_key="flow", label="% of high", color=DANGER if p["level"] == "extreme" else WATER),
                                ChartSeries(data_key="limit", label="High from here", color=AMBER),
                                ChartSeries(data_key="top", label=" ", color="transparent"),
                            ],
                            show_legend=False,
                            show_tooltip=False,
                            show_y_axis=False,
                            show_grid=False,
                            animate=False,
                        )
            with Row(gap=3, align="center", css_class="flex-wrap"):
                Text("What if High started at {{ limit }}%?", css_class="whitespace-nowrap")
                Slider(
                    name="limit",
                    min=80,
                    max=150,
                    step=1,
                    value=100,
                    aria_label="Treat as High at or above this percentage",
                    css_class="flex-1 basis-60",
                )
            what_if(i)


def level(i: dict, x: dict) -> Badge:
    """The level of a place. While the slider is moved, it shows what the level would be, with a question mark."""
    if i["hazard"] != "flood" or x["level"] == "extreme":  # Extreme has its own limit
        return Badge(x["level"].capitalize(), variant=LEVELS[x["level"]])
    seen = f"{exact(i, x)} >= limit ? 'High?' : {exact(i, x)} >= {evidence.WATCH} * limit ? 'Watch?' : 'Normal?'"
    return Badge(
        f"{{{{ limit == 100 ? '{x['level'].capitalize()}' : ({seen}) }}}}",
        variant=f"{{{{ limit == 100 ? '{LEVELS[x['level']]}' : 'outline' }}}}",
    )


def exact(i: dict, p: dict) -> float:
    """The flow in % of the high level, not rounded to a whole number: 97.9 is not 98."""
    high = next(x["high"] for x in evidence.SCENARIOS[i["scenario"]]["places"] if x["id"] == p["id"])
    return round(100 * i["evidence"]["flow"]["values"][p["id"]][i["clock"]] / high, 3)


def what_if(i: dict) -> None:
    """Stands wherever the slider changes something, because the AI can show the table without the chart."""
    now = sum(p["level"] in ("high", "extreme") for p in i["places"])
    count = " + ".join("1" if p["level"] == "extreme" else f"({exact(i, p)} >= limit ? 1 : 0)" for p in i["places"])
    with If("limit != 100"), Row(gap=2, align="center"):
        Badge("Preview, not saved", variant="info")
        Text(
            f"If High started at {{{{ limit }}}}%, {{{{ {count} }}}} places would be High or worse (currently {now})."
            + (" Extreme does not change, because it has its own limit." if any(p["level"] == "extreme" for p in i["places"]) else "")
        )
        Button("Back to 100%", variant="outline", size="sm", on_click=SetState("limit", 100))


SHAKING = {6: "strong", 7: "very strong", 8: "severe", 9: "violent", 10: "extreme"}


def least(i: dict) -> float:
    """The magnitude from which other earthquakes are listed."""
    return evidence.SCENARIOS[i["scenario"]]["around"]["minmagnitude"]


def quake_charts(i: dict) -> None:
    quakes, exposed = i["evidence"]["quakes"], [x for x in i["evidence"]["impact"]["people_by_shaking"] if x["people"]]
    start = datetime.fromisoformat(quakes["main"]["time"])

    def hours(q: dict) -> float:
        return round((datetime.fromisoformat(q["time"]) - start).total_seconds() / 3600, 2)

    dots = [{"hours": hours(q), "magnitude": q["magnitude"], "where": q["where"], "time": q["time"][11:16]} for q in quakes["others"]]
    with Card():
        with CardHeader():
            CardTitle("Earthquakes since the main one")
            Muted(f"Each dot is one earthquake of magnitude {least(i)} or more. Higher is stronger.")
        with CardContent():
            Svg(maps.quakes(quakes["main"]["magnitude"], plain(dots)))
    with Card():
        with CardHeader():
            CardTitle("People by strength of shaking")
            Muted("Estimated by USGS. Weaker shaking reached beyond the USGS map and is left out.")
        with CardContent(), Column(gap=3):
            most = max((x["people"] for x in exposed), default=0)
            for x in exposed:
                words = f"{x['shaking']}, {SHAKING.get(x['shaking'], '')}"
                with Row(gap=3, align="center"):
                    Text(words, css_class="w-28 shrink-0")
                    Progress(value=x["people"], max=most, size="lg", indicator_class="water", css_class="min-w-0 flex-1", aria_label=words)
                    Text(
                        f"{x['people'] / 1e6:.1f} million" if x["people"] >= 1e6 else f"{x['people']:,}",
                        css_class="w-24 shrink-0 text-right font-semibold",
                    )


def places(i: dict, _: bool) -> None:
    flood, p = i["hazard"] == "flood", stage.chosen(i)
    got = planning.moved(p or {"actions": []}, planning.needs(i)) if flood else {}
    rows = []
    with defer():  # the cells belong to the table, not to the card around it
        for x in i["places"]:
            row = {
                "place": Button(name(x["id"]), variant="link", size="sm", on_click=open_place(i["id"], x["id"])),
                "level": level(i, x),
            }
            if flood:
                flow = Sparkline(
                    aria_label=f"River flow at {name(x['id'])}", data=list(i["evidence"]["flow"]["values"][x["id"]].values()), height=24
                )
                row |= {
                    "flow": flow,
                    "percent": x["percent"],
                    "need": x["to_move"],
                    "got": got[x["id"]],
                    "left": max(0, x["to_move"] - got[x["id"]]),
                }
            else:
                row |= {"shaking": x["shaking"], "people": "no figure" if x["people"] is None else x["people"]}
            rows.append(row)
        if flood:
            rows += [
                {
                    "place": Button(name(g["place"]), variant="link", size="sm", on_click=open_place(i["id"], g["place"])),
                    "level": Badge("Unknown", variant="outline"),
                    "flow": "cannot be judged",
                }
                for g in i["gaps"]
            ]
    heads = (
        [
            ("place", "Place"),
            ("level", "Level"),
            ("flow", "Flow so far"),
            ("percent", "% of high"),
            ("need", "To move"),
            ("got", "Moved"),
            *([("left", "Left")] if p else []),
        ]
        if flood
        else [("place", "Place"), ("level", "Level"), ("shaking", "Shaking"), ("people", "People")]
    )
    numeric = {"percent", "need", "got", "left", "shaking", "people"}
    with Card(css_class="places flood" if flood else "places"):
        with CardHeader():
            CardTitle("Places")
            Muted("Click a place to see details." + (" Numbers of people to move, moved, and left behind are simulated." if flood else ""))
        with CardContent(), Column(gap=3):
            if flood:
                what_if(i)
            DataTable(
                columns=[
                    DataTableColumn(
                        key=k,
                        header=h,
                        sortable=k in numeric,
                        align="right" if k in numeric else "left",
                        format="number" if k == "people" else None,
                    )
                    for k, h in heads
                ],
                rows=rows,
            )


def state_of(i: dict) -> tuple[str, str]:
    """Where the chosen plan stands, in words, and the colour that goes with them."""
    r, done, p = i["request"], i["released"], stage.chosen(i)
    if p["conflicts"]:
        return "Conflict", "destructive"
    if done and done["up_to_date"]:
        return "Approved", "success"
    if r and r["kind"] == "release" and r["up_to_date"]:
        return {"waiting": "Waiting for approval", "declined": "Declined"}.get(r["status"], "Draft"), "warning"
    return "Draft", "secondary"


def left_out(i: dict, actions: list[dict]) -> list[str]:
    """Who a plan leaves behind, the most people first."""
    need = planning.needs(i)
    got = planning.moved({"actions": actions}, need)
    worst = sorted((p for p in need if got[p] < need[p]), key=lambda p: got[p] - need[p])
    return [f"{name(p)}: {got[p]} of {need[p]} moved, {need[p] - got[p]} left behind" for p in worst]


def capacities(i: dict) -> dict:
    return planning.capacity(i["scenario"])


def plan(i: dict, coordinator: bool) -> None:
    if i["hazard"] == "earthquake":
        return
    p, stages = stage.chosen(i), stage.packs(i)
    with Card():
        with CardHeader():
            CardTitle(f"Plan {p['id']}, {p['name']}" if p else "No plan is saved yet")
            if p:
                with Row(gap=2, align="center"):
                    words, colour = state_of(i)
                    Badge(words, variant=colour)
                    Badge("Simulated", variant="outline")
        if not p:
            return
        with CardContent(), Column(gap=3):
            for text in left_out(i, p["actions"]):
                Text(f"{text}.")
            board(i, p["actions"], p["id"] if coordinator else None)
            for text in p.get("idle", []):  # an older file has no such list
                Muted(f"{say(text)}.")
            if coordinator:
                submit(i)
            if stages["Compare"][0]:
                with Accordion(), AccordionItem(f"Compare the {len(i['plans'])} saved plans"):
                    compare(i, coordinator)


def submit(i: dict) -> None:
    if stage.packs(i)["Release"][0] and state_of(i)[0] in ("Draft", "Declined"):
        Button(
            "Submit for approval",
            css_class="self-start",
            disabled=BUSY,
            on_click=CallTool(
                "submit_plan",
                arguments={"incident_id": i["id"], "base_revision": i["revision"], "reason": "Submitted on the page"},
                on_success=SetState(own("ask", i["id"], i["revision"] + 1), True),
                on_error=SAY,
            ),
        )


def board(i: dict, actions: list[dict], plan_id: str | None) -> None:
    """One line for each crew. With a plan_id, the user can give a crew another place."""
    s, tasks, can = evidence.SCENARIOS[i["scenario"]], {a["crew"]: a for a in actions}, capacities(i)
    need = planning.needs(i)
    with Table():
        with TableHeader(), TableRow():
            for head in ("Crew (simulated)", "Place", "Moves"):
                TableHead(head, css_class="px-0 pr-3")
        with TableBody():
            for n, c in enumerate(s["crews"]):
                a, crew = tasks.get(c["id"]), c["id"]
                place = a["place"] if a else "free"
                with TableRow():
                    with TableCell(css_class="px-0 pr-3 whitespace-normal"):
                        sign(f'<path d="M0 8 h16" {stroke(n, 5)}/>', name(crew), "font-semibold")
                        Muted(f"from {name(c['home'])}" + (f", after {c['ready_after_hours']} hours" if c["ready_after_hours"] else ""))
                    with TableCell(css_class="px-0 pr-3"):
                        if plan_id:
                            choice = own("at", crew, i["id"], i["revision"])
                            with If("desk.running"):
                                Text(name(place))
                            with (
                                Else(),
                                Select(
                                    name=choice,
                                    value=place,
                                    size="sm",
                                    aria_label=f"Place of {name(crew)}",
                                    on_change=move(i, plan_id, crew, place, choice),
                                ),
                            ):
                                for p in need:
                                    if need[p] or p == place:
                                        SelectOption(
                                            value=p, label=f"{name(p)}, up to {can[crew][p]}", disabled=not can[crew][p] and p != place
                                        )
                                SelectOption(value="free", label="Free")
                        else:
                            Text(name(place))
                    TableCell(
                        f"{a['people']} people to the shelter in {name(a['shelter'])}" if a else "nobody",
                        css_class="px-0 whitespace-normal",
                    )


def move(i: dict, plan_id: str, crew: str, before: str, choice: str) -> CallTool:
    return CallTool(
        "assign_crew",
        arguments={
            "incident_id": i["id"],
            "base_revision": i["revision"],
            "plan": plan_id,
            "crew": crew,
            "place": "{{ $event == 'free' ? null : $event }}",
        },
        on_error=[SAY, SetState(choice, before)],
    )


def repairs(i: dict) -> list[dict]:
    """The options, while they can still be used."""
    open_ = stage.packs(i)["Repair"][0] and state_of(i)[0] in ("Conflict", "Draft", "Declined")
    return planning.options(i)[0] if open_ else []


def picked(i: dict) -> str:
    """The name of the choice. The list, the map and the details share it."""
    return own("pick", i["id"], i["revision"])


def saved(i: dict, option: dict) -> bool:
    """Whether the chosen plan does exactly this."""
    return sorted(option["actions"], key=str) == sorted(stage.chosen(i)["actions"], key=str)


def first(i: dict, found: list[dict]) -> str:
    """What is selected at the start: the option that is saved, so that nothing jumps after "Use this repair"."""
    return next((o["option"] for o in found if saved(i, o)), found[0]["option"])


def leaves(i: dict, actions: list[dict]) -> str:
    need = planning.needs(i)
    got = planning.moved({"actions": actions}, need)
    behind = sorted(((n - got[p], p) for p, n in need.items() if n > got[p]), reverse=True)
    says = [f"{'all ' if n == need[p] else ''}{n:,} in {name(p)}" for n, p in behind]
    return "Leaves " + (" and ".join(filter(None, (", ".join(says[:-1]), says[-1]))) if says else "nobody behind in the ranked places")


def repair(i: dict, coordinator: bool) -> None:
    """The hard choice. Every option is drawn at once and the page only switches between them, so a look costs nothing and saves nothing."""
    found = repairs(i)
    if not found:
        return
    total, now, top = sum(planning.needs(i).values()), stage.chosen(i)["actions"], planning.options(i)[1]
    where = {a["crew"]: a["place"] for a in now}
    with Column(gap=4, css_class="part pt-4"):
        with Column(gap=1):
            Heading("Ways to repair the plan", level=3, css_class="narrow text-[1.375rem]")
            Muted(
                "Select one to see what it does. Nothing is saved until " + ("you use it." if coordinator else "the coordinator uses it.")
            )
        with RadioGroup(name=picked(i), value=first(i, found), aria_label="Ways to repair the plan", css_class="choices"):
            for o in found:
                people = sum(a["people"] for a in o["actions"])
                Radio(option=o["option"], label=f"{o['name']}\nMoves {people:,} of {total:,}. {leaves(i, o['actions'])}.")
        with Pages(name=picked(i), value=first(i, found)):
            for o in found:
                same = saved(i, o)
                with Page(o["name"], value=o["option"]), Column(gap=3):
                    with Row(gap=2, align="center", css_class="flex-wrap"):
                        Badge("This is the current plan" if same else "Preview, not saved", variant="secondary" if same else "info")
                        changed = sum(where.get(c) != {a["crew"]: a["place"] for a in o["actions"]}.get(c) for c in capacities(i))
                        Text(f"Crews with a new place: {changed}")
                    board(i, o["actions"], None)
                    with Row(gap=2, css_class="flex-wrap"):
                        if coordinator and same:
                            submit(i)
                        elif coordinator:
                            Button(
                                "Use this repair",
                                disabled=BUSY,
                                on_click=CallTool(
                                    "apply_repair",
                                    arguments={"incident_id": i["id"], "base_revision": i["revision"], "option": o["option"]},
                                    on_success=ShowToast(f"Saved as a new plan: {o['name']}", variant="success"),
                                    on_error=SAY,
                                ),
                            )
                        asks = f'Explain the trade-off of the repair "{o["name"]}": who gains and who is left behind, compared with the other options?'
                        with If(f"!desk.replay || desk.replay.next == '{asks}'"):
                            Button(
                                "Explain this trade-off",
                                variant="outline",
                                disabled=BUSY,
                                on_click=ask(i["id"], asks),
                            )
        if (best := max(sum(a["people"] for a in o["actions"]) for o in found)) < top:
            Muted(
                f"There is a plan that moves {top:,} people. It is not offered because it leaves more places out to move {top - best} more people."
            )


def compare(i: dict, coordinator: bool) -> None:
    need, shown = planning.needs(i), i["plans"][-4:]
    got = {p["id"]: planning.moved(p, need) for p in shown}
    with Column(gap=3):
        if len(shown) < len(i["plans"]):
            Muted("The four newest are shown.")
        BarChart(
            aria_label="People moved from each place, by plan",
            data=[{"place": name(x), "need": n} | {f"plan{k}": got[k][x] for k in got} for x, n in need.items() if n],
            x_axis="place",
            series=[
                ChartSeries(data_key=f"plan{p['id']}", label=f"Plan {p['id']}", color=c)
                for p, c in zip(shown, PLANS[-len(shown) :], strict=True)
            ]
            + [ChartSeries(data_key="need", label="To move", color=TO_MOVE)],
            height=220,
            show_legend=True,
            show_y_axis=True,
            animate=False,
        )
        with Table(css_class="snug"):
            with TableHeader(), TableRow():
                for n, head in enumerate(("Plan", "People moved", "Places left out", "Conflicts", "")):
                    TableHead(head, css_class="text-right" if n else "")
            with TableBody():
                for p in shown:
                    with TableRow():
                        TableCell(f"{p['id']}, {p['name']}")
                        TableCell(f"{sum(got[p['id']].values()):,}", css_class="text-right")
                        TableCell(str(sum(n > 0 and not got[p["id"]][x] for x, n in need.items())), css_class="text-right")
                        TableCell(str(len(p["conflicts"])), css_class="text-right")
                        with TableCell(css_class="text-right"):
                            if p["id"] == i["chosen_plan"]:
                                Badge("Chosen", variant="secondary")
                            elif coordinator:
                                Button(
                                    "Choose this plan",
                                    variant="outline",
                                    size="sm",
                                    disabled=BUSY,
                                    on_click=CallTool(
                                        "choose_plan",
                                        arguments={"incident_id": i["id"], "base_revision": i["revision"], "plan": p["id"]},
                                        on_error=SAY,
                                    ),
                                )


def quake_gaps(i: dict) -> None:
    """These places are judged by their shaking. Only the number of people is missing."""
    if not i["gaps"]:
        return
    with Alert():
        AlertTitle(f"No population figure for {len(i['gaps'])} place{'s' * (len(i['gaps']) > 1)}")
        AlertDescription(
            "They are ranked by shaking alone. A missing figure does not mean that nobody lives there. "
            + " ".join(f"{name(g['place'])}: {reported(g)}" for g in i["gaps"] if g["report"])
        )
        with Row(gap=2):
            for g in i["gaps"]:
                Button(name(g["place"]), variant="outline", size="sm", on_click=open_place(i["id"], g["place"]))


def gaps(i: dict, _: bool) -> None:
    if i["hazard"] == "earthquake":
        return quake_gaps(i)
    for g in i["gaps"]:
        with Alert():
            AlertTitle(f"{name(g['place'])} cannot be judged")
            AlertDescription(f"{g['why'][0].upper()}{g['why'][1:]}. This does not mean that it is safe. {reported(g)}")
            with Row():
                Button("What is known nearby", variant="outline", size="sm", css_class="mt-2", on_click=open_place(i["id"], g["place"]))


def sources(i: dict) -> None:
    """What is real and what is not. This line does not depend on what the AI chose to show."""
    for kind, seen in i["evidence"].items():
        if kind != "clock":
            copy = f"recorded copy from {seen['recorded_on']}" if seen["data"] != "live" else "live"
            Muted(f"Real: {seen['source']} ({copy})." + (f" {seen['warning']}" if "warning" in seen else ""))
    if i["hazard"] == "flood":
        Muted("Simulated: crews, shelters, and the number of people to move. The high level is our own definition: exceeded on 1% of days.")
    else:
        Muted("Nothing here is simulated. This exercise ends with where to look first: it has no crews and no plan.")


def open_place(incident_id: str, place: str) -> list:
    here = f"desk.incident_id == '{incident_id}'"  # a late answer about another incident is dropped
    return [
        CallTool(
            "show_panel",
            arguments={"incident_id": incident_id, "kind": "place", "item": place},
            on_success=[
                SetState("item", f"{{{{ {here} ? '{place}' : item }}}}"),
                SetState("detail", f"{{{{ {here} ? $result.view : detail }}}}"),
            ],
            on_error=SAY,
        ),
        UpdateContext(content=f"The user is looking at {place} in {incident_id}."),  # studio.py drops it when another incident is open
    ]


def place(incident: dict, item: str, coordinator: bool) -> PrefabApp:
    """One place, with what is known about it. For a gap: what is known nearby, and a way to report from the field."""
    i, item = plain(incident), plain(item)
    p, gap = (next((x for x in some if x[k] == item), None) for some, k in ((i["places"], "id"), (i["gaps"], "place")))
    with auto_name_namespace("detail"):
        with PrefabApp(css_class="p-0") as app, Card():
            with CardHeader(), Row(gap=2, align="center", justify="between"):
                CardTitle(name(item))
                if p:
                    Badge(p["level"].capitalize(), variant=LEVELS[p["level"]])
                elif gap:
                    Badge("Unknown", variant="outline")
            with CardContent(), Column(gap=3):
                if not p and not gap:
                    Text(f"{item} is not a ranked place.")
                elif i["hazard"] == "flood":
                    river(i, p, item)
                else:
                    city(i, p)
                if gap:
                    unknown(i, gap, coordinator)
                with Row(gap=2):
                    with If("!desk.replay"):
                        Button(
                            "Ask about this place",
                            size="sm",
                            disabled=BUSY,
                            on_click=ask(i["id"], f"What is known about {name(item)}, and how sure is it?"),
                        )
                    Button(
                        "Close",
                        variant="ghost",
                        size="sm",
                        on_click=[SetState("item", ""), SetState("detail", None), UpdateContext(content="")],
                    )
    return app


def city(i: dict, p: dict) -> None:
    with Row(gap=6):
        Metric(label="Shaking, out of 10", value=str(p["shaking"]))
        Metric(label="People", value="no figure" if p["people"] is None else f"{p['people']:,}")
    at = next(n for n, x in enumerate(i["places"], 1) if x["id"] == p["id"])
    Text(f"Number {at} of {len(i['places'])} to check. Strongest shaking comes first, then more people.")
    Muted("This shows how strongly the ground shook, not what was destroyed.")


def river(i: dict, p: dict | None, item: str) -> None:
    about = next(x for x in evidence.SCENARIOS[i["scenario"]]["places"] if x["id"] == item)
    flow, rain = (i["evidence"][kind]["values"][item] for kind in ("flow", "rain"))
    if p:
        Text(f"{flow[i['clock']]:,.0f} m³/s on {planning.day(i['clock'])}, {p['percent']}% of its high level.")
        LineChart(
            aria_label=f"River flow at {name(item)} in m³/s, with its high level",
            data=[
                {"day": planning.day(d)[:2].strip(), "flow": round(v), "high": round(about["high"]), "top": round(about["record"])}
                for d, v in flow.items()
            ],
            x_axis="day",
            x_axis_label=f"{planning.day(i['clock']).split(' ', 1)[1]} {i['clock'][:4]}",
            height=240,
            series=[
                ChartSeries(data_key="flow", label="Flow, m³/s", color=WATER),
                ChartSeries(data_key="high", label="High", color=AMBER),
                ChartSeries(data_key="top", label=f"Highest day {'–'.join(evidence.years(i['scenario']))}", color=INK),
            ],
            show_legend=True,
            show_y_axis=True,
            animate=False,
        )
    Text(f"Rain: {rain[i['clock']]:.0f} mm on {planning.day(i['clock'])}, {sum(rain.values()):.0f} mm since {planning.day(min(rain))}.")
    BarChart(
        aria_label=f"Daily rain at {name(item)}, in mm",
        data=[{"day": planning.day(d)[:2].strip(), "rain": round(v)} for d, v in rain.items()],
        x_axis="day",
        height=110,
        series=[ChartSeries(data_key="rain", label="Rain, mm", color=WATER)],
        show_legend=False,
        show_y_axis=True,
        animate=False,
    )
    if p and (plan_ := stage.chosen(i)):
        sent = [f"{name(a['crew'])} ({a['people']})" for a in plan_["actions"] if a["place"] == item]
        Text(f"To move: {p['to_move']} (simulated). The plan sends {', '.join(sent) or 'nobody'}.")


def unknown(i: dict, gap: dict, coordinator: bool) -> None:
    if i["hazard"] == "flood":
        Text(f"This place cannot be judged: {gap['why']}. That does not mean that it is safe.")
    else:
        Text(f"{gap['why'][0].upper()}{gap['why'][1:]}. That does not mean that nobody lives there.")
    near = evidence.substitutes(i, gap["place"])[1]
    Muted(
        say(near["what"].replace(", ", " is ", 1), *(p["id"] for p in i["places"]))
        + (f", and it is {near['level'].title()}" if "level" in near else "")
        + f". {near['limit']}"
    )
    if gap["report"]:
        Text(reported(gap))
    if coordinator:
        report = own("report", i["id"], gap["place"], i["clock"])
        with Form(
            gap=3,
            on_submit=CallTool(
                "record_field_report",
                arguments={"incident_id": i["id"], "base_revision": i["revision"], "place": gap["place"], "report": f"{{{{ {report} }}}}"},
                on_success=[SetState(report, ""), ShowToast("Report saved. It does not close the gap.", variant="success")],
                on_error=SAY,
            ),
        ):
            Input(name=report, placeholder="What does the field report?", aria_label="Report from the field", max_length=300)
            Button(
                "Save report",
                variant="outline",
                size="sm",
                button_type="submit",
                disabled=f"{{{{ !{report} || desk.running || moving }}}}",
            )
