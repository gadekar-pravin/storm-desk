"""The Prefab parts of the page. Step 0 has only what the bridge needs; the real dashboard comes in step 4."""

from __future__ import annotations

import re

from prefab_ui.actions import SetInterval, SetState, ShowToast
from prefab_ui.actions.mcp import CallTool, SendMessage, UpdateContext
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Badge,
    Button,
    Card,
    CardContent,
    CardHeader,
    CardTitle,
    Column,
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
from prefab_ui.components.control_flow import ForEach, If
from prefab_ui.rx import auto_name_namespace

SAY = ShowToast("{{ $error }}", variant="error")


def plain(value):
    """Prefab calculates what stands in double braces. Text from the AI, the user or a source is only ever text."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return re.sub(r"\{(?=\{)", "{ ", value) if isinstance(value, str) else value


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
        "desk": {"event": -1, "incident_id": None, "clock": "", "messages": [], "running": False},
        "main": None,
        "detail": None,
        "item": "",
        "words": "",
        "lost": False,
    }
    with PrefabApp(title="Storm Desk", state=state, on_mount=look()) as app:
        with Column(gap=4):
            with Row(gap=3, align="center"):
                Heading("Storm Desk", level=1)
                Badge("Training exercise", variant="secondary")
                Badge("Coordinator" if coordinator else "Observer, read-only")
                Text("{{ desk.clock }}")
                with If("lost"):
                    Badge("Connection lost, trying again", variant="destructive")
            Slot("main")
            Slot("detail")
            with Row(gap=2):
                Input(name="words", placeholder="Ask the duty officer")
                Button(
                    "Send",
                    disabled="{{ !words || desk.running }}",
                    on_click=SendMessage("{{ words }}", on_success=SetState("words", ""), on_error=SAY),
                )
            with ForEach("desk.messages"):
                Text("{{ $item.who }}: {{ $item.text }}")
    return app


def main_area(incident: dict, headline: str, order: list[str]) -> PrefabApp:
    """What the AI chose to show. The headline is its own; every number comes from the file."""
    incident, headline = plain(incident), plain(headline)
    with auto_name_namespace("main"):
        with PrefabApp() as app:
            with Card():
                with CardHeader():
                    CardTitle(headline)
                    Muted(f"{incident['title']}, {incident['clock']}, revision {incident['revision']}")
                with CardContent():
                    with Column(gap=4):
                        for panel in order:
                            if panel == "numbers":
                                with Row(gap=6):
                                    Metric(
                                        label="Places High or worse",
                                        value=str(sum(p["level"] in ("high", "extreme", "severe") for p in incident["places"])),
                                    )
                                    Metric(label="Plans", value=str(len(incident["plans"])))
                            elif panel == "places":
                                places(incident)
                            elif panel == "plan":
                                for p in incident["plans"]:
                                    Text(
                                        f"Plan {p['id']}, {p['name']}: "
                                        + "; ".join(f"{a['crew']} to {a['place']}, {a['people']} people" for a in p["actions"])
                                    )
                            elif panel == "gaps":
                                for g in incident["gaps"]:
                                    Text(f"{g['place'].title()} cannot be judged: {g['why']}.")
    return app


def places(incident: dict) -> None:
    with Table():
        with TableHeader(), TableRow():
            for head in ("Place", "Level", ""):
                TableHead(head)
        with TableBody():
            for p in incident["places"]:
                with TableRow():
                    TableCell(p["id"].title())
                    TableCell(p["level"].title())
                    with TableCell():
                        Button("Look closer", variant="outline", size="sm", on_click=open_place(incident["id"], p["id"]))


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
        with PrefabApp() as app:
            with Card(), CardContent():
                if p is None:
                    Text(f"{item} is not a ranked place.")
                else:
                    Text(f"{item.title()}: {p['level'].title()}, revision {incident['revision']}")
                    others = [q["id"] for q in incident["places"] if q["id"] != item]
                    with Row(gap=2):
                        Button(f"Next: {others[0].title()}", on_click=open_place(incident["id"], others[0]))
                        Button(
                            "Ask about this place",
                            variant="outline",
                            on_click=SendMessage(f"Why is {item.title()} {p['level']}?", on_error=SAY),
                        )
                        Button(
                            "Close", variant="ghost", on_click=[SetState("item", ""), SetState("detail", None), UpdateContext(content="")]
                        )
    return app
