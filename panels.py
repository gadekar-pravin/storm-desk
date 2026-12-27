"""The Prefab parts of the page. A simple dashboard; step 4 adds the repair, the plan board and the interactive chart."""

from __future__ import annotations

import re

from prefab_ui.actions import SetInterval, SetState, ShowToast
from prefab_ui.actions.mcp import CallTool, SendMessage, UpdateContext
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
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
    Grid,
    Heading,
    Input,
    Metric,
    Muted,
    Row,
    Slot,
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
    Text,
)
from prefab_ui.components.charts import ChartSeries, LineChart
from prefab_ui.components.control_flow import ForEach, If
from prefab_ui.rx import auto_name_namespace

import evidence
import planning
import stage

SAY = ShowToast("{{ $error }}", variant="error")
COLOURS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac")  # one for each place, whatever its rank
LEVELS = {
    "extreme": "destructive",
    "severe": "destructive",
    "high": "warning",
    "very strong": "warning",
    "watch": "info",
    "normal": "secondary",
}
BUSY = "{{ desk.running }}"


def plain(value):
    """Prefab calculates what stands in double braces. Text from the AI, the user or a source is only ever text."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return re.sub(r"\{(?=\{)", "{ ", value) if isinstance(value, str) else value


def name(place: str) -> str:
    return place.replace("-", " ").title()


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
                SetState("main", f"{{{{ {newer} ? $result.main : main }}}}"),
                SetState("desk", f"{{{{ {newer} ? $result.desk : desk }}}}"),
                SetState("lost", False),
            ],
        ),
    )


def frame(coordinator: bool) -> PrefabApp:
    """The page that is opened once and never loaded again."""
    state = {
        "desk": {"event": -1, "incident_id": None, "clock": "", "messages": [], "steps": [], "running": False, "received": 3},
        "main": None,
        "detail": None,
        "item": "",
        "words": "",
        "reason": "",
        "lost": False,
    }
    with PrefabApp(title="Storm Desk", state=state, on_mount=look()) as app:
        with Column(gap=4, css_class="p-4"):
            with Row(gap=3, align="center"):
                Heading("Storm Desk", level=1)
                Badge("Training exercise", variant="secondary")
                Badge("Coordinator" if coordinator else "Observer, read-only", variant="outline")
                with If("lost"):
                    Badge("Connection lost, trying again", variant="destructive")
            Muted("Not an official warning, and not a judgement of the real response.")
            with Grid(columns={"default": 1, "lg": 3}, gap=4):
                with Column(gap=4, css_class="lg:col-span-2 min-w-0"):
                    with If("!main"):
                        with Card(), CardContent():
                            Text("No incident is open. Describe a disaster to the duty officer, for example:")
                            Muted(
                                "Kerala, 14 August 2018: the rivers are rising after days of heavy rain. Open an incident, find out which "
                                "places are in danger, save a response plan, and show me the dashboard."
                            )
                    Slot("main")
                    Slot("detail")
                with Column(gap=3, css_class="min-w-0"):
                    with Card():
                        with CardHeader():
                            CardTitle("Duty officer")
                        with CardContent(), Column(gap=3):
                            with If("desk.running"), Row(gap=2, align="center"):
                                Badge("Working", variant="info")
                                Button("Stop", variant="outline", size="sm", on_click=CallTool("stop_run", arguments={}, on_error=SAY))
                            Input(name="words", placeholder="Ask the duty officer")
                            Button(
                                "Send",
                                disabled="{{ !words || desk.running }}",
                                on_click=SendMessage("{{ words }}", on_success=SetState("words", ""), on_error=SAY),
                            )
                            with ForEach("desk.messages"):
                                Text("{{ $item.who }}: {{ $item.text }}")
                    with Card():
                        with CardHeader():
                            CardTitle("Tool log")
                            Muted("The duty officer started with 3 tools and has received {{ desk.received }} of 28 so far.")
                        with CardContent(), Column(gap=2):
                            with ForEach("desk.steps"), Column(gap=0):
                                Text("{{ $item.ok ? '' : 'Refused: ' }}{{ $item.tool }} {{ $item.for }}", css_class="font-mono text-sm")
                                with If("$item.said"):
                                    Muted("{{ $item.said }}")
    return app


def main_area(incident: dict, headline: str, order: list[str], coordinator: bool) -> PrefabApp:
    """What the AI chose to show. The headline is its own; every number comes from the file. A decision that waits always comes first."""
    s, stages = evidence.SCENARIOS[incident["scenario"]], stage.packs(incident)
    i, headline = plain(incident), plain(headline)
    waits = i["request"] if i["request"] and i["request"]["status"] == "waiting" else None
    # Two things never depend on the AI: the plan that the user is asked about with its evidence, and what cannot be judged.
    order = list(dict.fromkeys([*order, *(["plan", "places"] if waits and waits["kind"] == "release" else []), "gaps"]))
    draw = {"numbers": numbers, "chart": chart, "places": places, "plan": plan, "gaps": gaps}
    with auto_name_namespace("main"):
        with PrefabApp(css_class="p-0") as app:
            with Column(gap=4):
                with Card():
                    with CardHeader():
                        CardTitle(headline if headline.strip() else facts(i))
                        with Row(gap=2, align="center"):
                            Muted(f"{i['title']}, {planning.day(i['clock'])} {i['clock'][:4]}, revision {i['revision']}")
                            if coordinator and s["next_clock"] and i["clock"] != s["next_clock"]:
                                Button("Next day", variant="outline", size="sm", disabled=BUSY, on_click=next_day(i, s["next_clock"]))
                        Muted(f"Goal: {i['goal']}")
                if waits:
                    decision(i, coordinator)
                if not i["evidence"]:
                    with Card(), CardContent():
                        Text("No evidence is saved yet, so nothing is judged.")
                else:
                    for panel in order:
                        draw[panel](i, coordinator and stages["Release"][0])
                    sources(i)
    return app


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
        "Waiting for approval": "waits for approval",
        "Declined": "was declined",
    }
    return f"{says}. Plan {p['id']} {now.get(state_of(i)[0], 'is a draft')}"


def next_day(i: dict, later: str) -> CallTool:
    then = "Check the plan, find ways to repair it, and recommend one." if i["plans"] else "Tell me what changed."
    return CallTool(
        "advance_clock",
        arguments={"incident_id": i["id"], "base_revision": i["revision"]},
        on_success=SendMessage(f"The clock moved to {planning.day(later)}. {then}", on_error=SAY),
        on_error=SAY,
    )


def decision(i: dict, coordinator: bool) -> None:
    """Everything that the approval is about. The fingerprint that goes back proves which version was on the screen."""
    r, p = i["request"], stage.chosen(i)
    delete = r["kind"] == "delete"
    with Card():
        with CardHeader():
            CardTitle("Delete this incident?" if delete else f"Release plan {p['id']}, {p['name']}?")
            Muted(f"{i['id']}. Reason given: {r['reason']}")
        with CardContent(), Column(gap=2):
            if not r["up_to_date"]:
                Text(
                    "Something changed after this was submitted, so it can no longer be approved. "
                    + ("Ask for the deletion again if you still want it." if delete else "Submit it again.")
                )
                return
            if delete:
                Text("The incident and its evidence will be lost. This cannot be undone.")
                for q in i["plans"]:
                    Text(f"• Also lost: plan {q['id']}, {q['name']}")
            else:
                Text("The plan is shown below. If you approve it, you accept:" if p["shortfalls"] or i["gaps"] else "Nothing is left open.")
                for text in p["shortfalls"]:
                    Text(f"• {text[0].upper()}{text[1:]}")
                for g in i["gaps"]:
                    Text(f"• {name(g['place'])} cannot be judged" + (f". Report: {g['report']['text']}" if g["report"] else ""))
            if not coordinator:
                Muted("Only the coordinator can decide.")
                return
            shown = {"incident_id": i["id"], "request_id": r["id"], "fingerprint_shown": r["fingerprint"]}
            Input(name="reason", placeholder="If you decline: why?", max_length=200)
            with Row(gap=2):
                Button(
                    "Delete for good" if delete else "Approve",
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
                        arguments=shown | {"decision": "decline", "reason": "{{ reason }}"},
                        on_success=[ShowToast("Declined", variant="success"), SetState("reason", "")],
                        on_error=SAY,
                    ),
                )


def numbers(i: dict, _: bool) -> None:
    with Row(gap=6):
        if i["hazard"] == "earthquake":
            Metric(label="Strongest shaking", value=str(i["places"][0]["shaking"]))
            Metric(label="Places with strong shaking", value=str(len(i["places"])))
            Metric(label="Without a population figure", value=str(len(i["gaps"])))
            return
        need, p = planning.needs(i), stage.chosen(i)
        got = planning.moved(p or {"actions": []}, need)
        crews = evidence.SCENARIOS[i["scenario"]]["crews"]
        busy = {a["crew"] for a in p["actions"] if a["people"]} if p else set()
        Metric(label="Places High or worse", value=str(sum(x["level"] in ("high", "extreme") for x in i["places"])))
        Metric(label="People moved (simulated)", value=f"{sum(got.values()):,} of {sum(need.values()):,}")
        Metric(label="Places left out", value=str(sum(n > 0 and not got[x] for x, n in need.items())))
        Metric(label="Free crews", value=str(len(crews) - len(busy)))


def chart(i: dict, _: bool) -> None:
    if i["hazard"] == "earthquake":
        return  # its chart comes with the earthquake dashboard, step 6
    shown = [p for p in evidence.SCENARIOS[i["scenario"]]["places"] if evidence.judged(p)]
    flows = i["evidence"]["flow"]["values"]
    rows = [
        {"day": planning.day(d), "limit": 100} | {p["id"]: round(100 * flows[p["id"]][d] / p["high"]) for p in shown}
        for d in flows[shown[0]["id"]]
    ]
    with Card():
        with CardHeader():
            CardTitle("Rivers, in % of their high level")
        with CardContent():
            LineChart(
                aria_label="River flow for each day, in percent of the high level of each place",
                data=rows,
                x_axis="day",
                height=260,
                series=[ChartSeries(data_key=p["id"], label=name(p["id"]), color=c) for p, c in zip(shown, COLOURS, strict=True)]
                + [ChartSeries(data_key="limit", label="High level", color="#666666")],
                show_legend=True,
                show_y_axis=True,
                animate=False,
            )


def places(i: dict, _: bool) -> None:
    flood = i["hazard"] == "flood"
    with Card():
        with CardHeader():
            CardTitle("Places")
        with CardContent(), Table():
            with TableHeader(), TableRow():
                for head in (
                    ("Place", "Level", "Of its high level", "To move (simulated)", "")
                    if flood
                    else ("Place", "Level", "Shaking", "People", "")
                ):
                    TableHead(head)
            with TableBody():
                for p in i["places"]:
                    with TableRow():
                        TableCell(name(p["id"]))
                        with TableCell():
                            Badge(p["level"].title(), variant=LEVELS[p["level"]])
                        TableCell(f"{p['percent']}%" if flood else str(p["shaking"]))
                        people = p["to_move"] if flood else p["people"]
                        TableCell("no figure" if people is None else f"{people:,}")
                        with TableCell():
                            Button("Look closer", variant="outline", size="sm", on_click=open_place(i["id"], p["id"]))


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


def plan(i: dict, may_submit: bool) -> None:
    p = stage.chosen(i)
    if i["hazard"] == "earthquake":
        return
    with Card():
        with CardHeader():
            CardTitle(f"Plan {p['id']}, {p['name']}" if p else "No plan is saved yet")
            if p:
                with Row(gap=2, align="center"):
                    words, colour = state_of(i)
                    Badge(words, variant=colour)
                    Badge("Simulated", variant="outline")
                    if words == "Waiting for approval":
                        Muted("The decision is at the top of the page.")
                    if len(i["plans"]) > 1:
                        Muted(f"{len(i['plans'])} plans are saved; this one is chosen.")
        if not p:
            return
        with CardContent(), Column(gap=3):
            for text in p["conflicts"]:
                with Alert(variant="destructive"):
                    AlertTitle("Conflict")
                    AlertDescription(f"{text[0].upper()}{text[1:]}.")
            for text in p["shortfalls"]:
                Text(f"{text[0].upper()}{text[1:]}.")
            with Table():
                with TableHeader(), TableRow():
                    for head in ("Crew", "Place", "Shelter", "People"):
                        TableHead(head)
                with TableBody():
                    for a in p["actions"]:
                        with TableRow():
                            for cell in (name(a["crew"]), name(a["place"]), name(a["shelter"]), f"{a['people']:,}"):
                                TableCell(cell)
            if may_submit and state_of(i)[0] in ("Draft", "Declined"):
                Button(
                    "Submit for approval",
                    disabled=BUSY,
                    on_click=CallTool(
                        "submit_plan",
                        arguments={"incident_id": i["id"], "base_revision": i["revision"], "reason": "Submitted on the page"},
                        on_error=SAY,
                    ),
                )


def gaps(i: dict, _: bool) -> None:
    for g in i["gaps"]:
        with Alert():
            AlertTitle(f"{name(g['place'])} cannot be judged")
            AlertDescription(
                f"{g['why'][0].upper()}{g['why'][1:]}. This does not mean that it is safe."
                + (
                    f" Report from the {g['report']['by']}, {planning.day(g['report']['clock'])}: {g['report']['text']}"
                    if g["report"]
                    else ""
                )
            )


def sources(i: dict) -> None:
    """What is real and what is not. This line does not depend on what the AI chose to show."""
    for kind, seen in i["evidence"].items():
        if kind != "clock":
            copy = f"recorded copy of {seen['recorded_on']}" if seen["data"] != "live" else "live"
            Muted(f"Real: {seen['source']} ({copy})." + (f" {seen['warning']}" if "warning" in seen else ""))
    if i["hazard"] == "flood":
        Muted("Simulated: crews, shelters, and the number of people to move. The high level is our own definition: exceeded on 1% of days.")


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
        UpdateContext(content=f"The user is looking at {place}."),
    ]


def place(incident: dict, item: str) -> PrefabApp:
    incident, item = plain(incident), plain(item)
    p = next((p for p in incident["places"] if p["id"] == item), None)
    with auto_name_namespace("detail"):
        with PrefabApp(css_class="p-0") as app:
            with Card(), CardContent():
                if p is None:
                    Text(f"{item} is not a ranked place.")
                else:
                    known = f"{p['percent']}% of its high level" if incident["hazard"] == "flood" else f"shaking {p['shaking']}"
                    Text(f"{name(item)}: {p['level'].title()}, {known}, revision {incident['revision']}")
                    others = [q["id"] for q in incident["places"] if q["id"] != item]
                    with Row(gap=2):
                        Button(f"Next: {name(others[0])}", on_click=open_place(incident["id"], others[0]))
                        Button(
                            "Ask about this place",
                            variant="outline",
                            on_click=SendMessage(f"Why is {name(item)} {p['level']}?", on_error=SAY),
                        )
                        Button(
                            "Close", variant="ghost", on_click=[SetState("item", ""), SetState("detail", None), UpdateContext(content="")]
                        )
    return app
