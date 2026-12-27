"""The tool log: one line for each call of the AI, and a window with its parameters and its result.

The window shows any answer, not only those of today's tools: names and values as a list, lists of things as tables, and the raw JSON on a
switch. Nothing is left out without saying so."""

from __future__ import annotations

import json
from collections import Counter

from prefab_ui.actions import SetState
from prefab_ui.actions.mcp import CallTool
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Button,
    Code,
    Column,
    Dialog,
    Div,
    Else,
    ForEach,
    Heading,
    Icon,
    If,
    Muted,
    Row,
    Slot,
    Span,
    Switch,
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
    Text,
)

KINDS = ("Search", "Incident", "Evidence", "Plan", "Dashboard", "Other")  # of work, each with its colour in theme.py
ROWS = 60  # of one table; more is in the raw JSON
DEEPEST = 4


# ---------- the line ----------
def gist(tool: str, args: dict, answer: dict) -> str:
    """The values that matter most, in a few words. An answer in a form that this does not know gets none."""
    try:
        places, plan = answer.get("places"), answer.get("plan")
        if tool == "search_tools":
            found = ", ".join(t["name"] for t in answer["open_now"])
            return f"Found {found}" if found else " ".join(c["why"] for c in answer.get("closed_now", [])) or "Nothing found"
        if tool == "create_incident":
            return f"{args['place']}, {args['date']}"
        if tool in ("get_river_flow", "get_rainfall"):
            return f"{len(places)} places on {answer['day']}, {answer['data']}"
        if tool in ("rank_flood_places", "rank_quake_areas"):
            levels = ", ".join(f"{n} {level}" for level, n in Counter(p["level"] for p in places).items())
            return levels + (f", {len(answer['gaps'])} cannot be judged" if answer["gaps"] else "")
        if tool == "list_resources":
            return f"{len(answer['crews'])} crews, {len(answer['shelters'])} shelters"
        if tool == "check_plan":
            return f"{answer['people_moved']:,} of {answer['people_to_move']:,} people, conflicts: {len(answer['conflicts'])}"
        if tool == "suggest_repairs":
            return f"{len(answer['options'])} options"
        if tool == "submit_plan":
            return "Waiting for the coordinator"
        if tool == "get_quake_facts":
            return f"Magnitude {answer['main_earthquake']['magnitude']}"
        if tool == "get_shaking_by_city":
            top = answer["strongest"][0]
            return f"Strongest: {top['city']}, {top['shaking']}"
        if tool == "open_dashboard":
            return f"{len(args['panels'])} panels"
        if tool == "choose_plan":
            return f"Plan {args['plan']}"
        if tool == "compare_plans":
            return f"Plans {', '.join(args['plans'])}"
        if tool == "get_detail":
            return args["ref"]
        if isinstance(plan, dict):
            return f"{len(plan['actions'])} crews, {sum(a['people'] for a in plan['actions']):,} people"
        if tool == "read_incident":
            return f"Revision {answer['revision']}"
    except (LookupError, TypeError, ValueError, AttributeError):
        pass
    return ""


def mark(ok: str | bool) -> None:
    for icon, css, when in (("check", "tick", ok), ("x", "tick no", f"!{ok}" if isinstance(ok, str) else not ok)):
        if isinstance(ok, str):
            with If(when), Div(css_class=css):
                Icon(icon, size="sm")
        elif when:
            with Div(css_class=css):
                Icon(icon, size="sm")


def look_at(n: str | int, move: int, say, work: bool = False) -> CallTool:
    """`work`: from the page of a replay. On the observer page it shows the calls of the coordinator, and not its own."""
    return CallTool(
        "show_call",
        arguments={"n": n, "move": move, "work": work},
        on_success=[SetState("call_about", "{{ $result.about }}"), SetState("call", "{{ $result.view }}"), SetState("call_open", True)],
        on_error=say,
    )


def named(say, work: bool = False) -> None:
    """What a call did and its most important values. The name opens the window; in a row of the class "call", the whole row does."""
    with Column(gap=0, css_class="min-w-0 flex-1"):
        Button("{{ $item.title }}", variant="link", css_class="call-name", on_click=look_at("{{ $item.n }}", 0, say, work))
        with If("$item.gist"):
            Text("{{ $item.gist }}", css_class="break-words text-sm text-muted-foreground")


def log(say) -> None:
    """The list. Its newest request is on top; the calls of a request stand in the order in which they happened."""
    with If("desk.log.length"):
        Muted("Newest requests first. Click a call to see its parameters and result.")
    with Else():
        Muted("No tool calls yet.")
    with ForEach("desk.log"), Column(gap=0, css_class="pt-2"):
        with Div(css_class="border-b border-foreground pb-1.5"):
            Text("{{ $item.asked }}", css_class="line-clamp-3 text-sm font-semibold")
        with ForEach("$item.calls"), Row(gap=2, align="start", css_class="call border-b border-border py-2"):
            mark("$item.ok")
            with Column(gap=0, css_class="min-w-0 flex-1"):
                named(say)
                with Row(gap=2, align="center", justify="between", css_class="mt-1 flex-wrap"):
                    Text("{{ $item.tool }}", css_class="break-all font-mono text-xs")
                    for kind in KINDS:
                        with If(f"$item.kind == '{kind}'"):
                            Text(kind, css_class=f"kind {kind.lower()}")


def older() -> None:
    with If("desk.more_calls"):
        Muted("{{ desk.more_calls }} earlier calls are not listed. Use Previous call in the window to go back to them.")


def window() -> None:
    """Opened by a click in the list. It is outside of the parts that are drawn again, so news does not close it."""
    with Dialog(title="{{ call_about.title }}", description="{{ call_about.tool }}", name="call_open"):
        Button("Tool call", css_class="hidden")
        with Div(css_class="call-window"):
            Slot("call")


# ---------- the window ----------
def label(key: str) -> str:
    return (key[:1].upper() + key[1:]).replace("_", " ")


def is_simple(v) -> bool:
    return not isinstance(v, (dict, list)) or (isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v))


def words(v) -> str:
    """A value in a table or beside its name."""
    if v is None or v in ([], {}, ""):
        return "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return f"{v:,}"
    if isinstance(v, list):
        return ("; " if any(isinstance(x, dict) or (isinstance(x, str) and " " in x) for x in v) else ", ").join(words(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{label(k)}: {words(x)}" for k, x in v.items())
    return str(v)


def table(rows: list[dict]) -> None:
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with Div(css_class="overflow-x-auto"), Table(css_class="snug"):
        with TableHeader(), TableRow():
            for k in keys:
                TableHead(label(k))
        with TableBody():
            for r in rows[:ROWS]:
                with TableRow():
                    for k in keys:
                        number = isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool)
                        TableCell(words(r[k]) if k in r else "", css_class="tabular-nums" if number else "")
    if len(rows) > ROWS:
        Muted(f"{len(rows) - ROWS} more rows are in the raw JSON.")


def show(v, depth: int = 0) -> None:
    """Any value of a JSON answer, as a list of names and values, as a table, or as text."""
    if isinstance(v, dict) and v and depth < DEEPEST:
        simple = {k: x for k, x in v.items() if is_simple(x)}
        if simple:
            with Div(css_class="facts"):
                for k, x in simple.items():
                    Text(label(k), css_class="font-semibold")
                    Text(words(x), css_class="min-w-0 break-words")
        for k, x in v.items():
            if k not in simple:
                with Column(gap=2):
                    Text(label(k), css_class="border-b border-border pb-1 font-semibold")
                    with Column(gap=4, css_class="" if isinstance(x, list) else "pl-4"):
                        show(x, depth + 1)
    elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
        flat = all(is_simple(y) or (isinstance(y, dict) and all(is_simple(z) for z in y.values())) for x in v for y in x.values())
        if flat or depth + 1 >= DEEPEST:
            table(v)
            return
        with Column(gap=4):
            for x in v[:ROWS]:
                with Column(gap=4, css_class="border-l-4 border-border pl-3"):
                    show(x, depth + 1)
            if len(v) > ROWS:
                Muted(f"{len(v) - ROWS} more entries are in the raw JSON.")
    else:
        Text(words(v), css_class="break-words")


def found(answer: dict) -> None:
    """A search answers with the full description of each tool. Here the names of its parameters are enough."""
    if tools := answer.get("open_now"):
        table(
            [
                {
                    "tool": t["name"],
                    "description": t["description"],
                    "parameters": ", ".join(
                        k + ("" if k in t["arguments"].get("required", []) else " (optional)") for k in t["arguments"].get("properties", {})
                    ),
                }
                for t in tools
            ]
        )
        Muted("Types and descriptions of the parameters are in the raw JSON.")
    show({k: v for k, v in answer.items() if k != "open_now"} or None) if len(answer) > 1 or not tools else None


def part(title: str) -> None:
    Heading(title, level=3, css_class="narrow text-xl")


def pretty(value) -> str:
    """JSON with its values as they are. Of two braces in a text, the second one is written as JSON also allows, or Prefab would calculate it."""
    return json.dumps(value, ensure_ascii=False, indent=2).replace("{{", "{\\u007b")


def answer_of(event: dict):
    """The result as JSON, or as the text that it is."""
    try:
        return json.loads(event["result"])
    except (ValueError, RecursionError):
        return event["result"]


def given(event: dict) -> dict:
    """The parameters of a call. If the AI put something beside them, all of it is shown."""
    args = event["args"]
    if event["tool"] == "call_tool" and set(args) <= {"name", "arguments"} and isinstance(args.get("arguments", {}), dict):
        return args.get("arguments", {})
    return args


def details(call: dict, at: int, of: int, plain, say, work: bool = False) -> PrefabApp:
    """What the window shows for one call."""
    event = call["event"]
    raw = given(event)
    raw_answer = answer_of(event)
    args, answer = plain(raw), plain(raw_answer)
    with PrefabApp(css_class="p-0") as app, Column(gap=4):
        with Row(gap=3, align="center", css_class="flex-wrap"):
            mark(event["ok"])
            Text(call["kind"], css_class=f"kind {call['kind'].lower()}")
            Text(f"Call {at + 1} of {of}", css_class="flex-1 whitespace-nowrap")
            Switch(name="call_json", label="Show raw JSON")
        if (
            at % 2
        ):  # so that this part is in another place than for the call before or after, and the browser does not keep how far it was scrolled
            Span("", css_class="hidden")
        with Div(css_class="scrolls call-body"):
            with If("call_json"), Column(gap=4):
                part("Parameters")
                Code(pretty(raw), language="json")
                part("Result")
                if isinstance(raw_answer, str):
                    Text(answer, css_class="break-words font-mono text-sm")
                else:
                    Code(pretty(raw_answer), language="json")
            with Else(), Column(gap=4):
                part("Parameters")
                if args:
                    show(args)
                else:
                    Muted("This tool call has no parameters.")
                part("Result")
                if not event["ok"]:
                    with Div(css_class="now"):
                        Text(answer if isinstance(answer, str) else words(answer), css_class="break-words")
                elif call["tool"] == "search_tools" and isinstance(answer, dict):
                    found(answer)
                else:
                    show(answer)
        with Row(gap=2, justify="between"):
            Button("Previous call", variant="outline", disabled=at == 0, on_click=look_at(call["n"], -1, say, work))
            last = "last_work" if work else "last_call"
            Button(
                "Next call", variant="outline", disabled=f"{{{{ desk.{last} == {call['n']} }}}}", on_click=look_at(call["n"], 1, say, work)
            )
    return app
