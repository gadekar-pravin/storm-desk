"""The Storm Desk page: a local web server that hosts the Prefab app, runs the AI, and passes clicks on to the MCP server.

Run it:  uv run python studio.py     then open the address it prints
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hmac
import json
import logging
import os
import secrets
import socket
import sys
import tempfile
from pathlib import Path

import uvicorn
from fastmcp import Client
from prefab_ui.renderer import get_renderer_html
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Route

import agent
import calls
import panels
import planning
import replay
import stage
import theme

HERE = Path(__file__).parent
ROLES = ("observer", "agent", "coordinator")
PAGE_MAY_CALL = {
    "poll_desk",
    "stop_run",  # these four are answered here, like the poll; they are no MCP tools
    "open_incident",
    "start_replay",
    "ask",
    "show_call",  # so is this one, from the log of this page
    "show_panel",
    "advance_clock",
    "decide",
    "assign_crew",
    "record_field_report",
    "apply_repair",
    "choose_plan",
    "submit_plan",
}
MAX_TEXT = 500
CALLS = 60  # in the tool log on the page
WAIT = "The duty officer is still working. Wait for the answer, then send this again."
SAVING = "Your last click is still being processed. Wait a moment, then try again."


# What the user reads when a click is refused. The text for the model stays in the tool log.
PLAIN = {
    "CHANGED_MEANWHILE": "Something changed just before your click, so nothing was saved. Wait a second for the latest state, then try again.",
    "CHANGED_SINCE_SHOWN": "Something changed after this request was made, so it can no longer be approved. Nothing was done. Check the current state, then request it again.",
    "ALREADY_DECIDED": "This request is no longer waiting for a decision. Nothing was changed.",
    "ALREADY_APPROVED": "This plan is already approved, and nothing has changed since.",
    "HAS_CONFLICTS": "The plan has a conflict, so it cannot be submitted. Repair it first.",
    "NOT_OPEN_YET": "This is not possible in the current state of the incident. Nothing was changed.",
    "END_OF_EXERCISE": "This is the last day of the exercise. The clock did not move.",
    "SOURCE_FAILED": "There is no usable evidence for this step right now. Nothing was changed, and no value was made up. Try again in a moment.",
    "BAD_ARGUMENTS": "This input is missing something, or it is too short or too long. Nothing was changed.",
    "READ_ONLY": "This page is read-only. Only the coordinator can make changes.",
    "NO_INCIDENT": "This incident no longer exists.",
    "DAMAGED_FILE": "This incident file cannot be read. It was left unchanged.",
    "BUSY": "Another change is being saved. Please try again.",
}
# The search shows most tools only when they are open, so the MCP client warns at every call that it does not know them.
logging.getLogger("client").addFilter(lambda r: "not listed by server" not in r.getMessage())
MOVED_ON = "Another incident is open now, so nothing was changed. Wait a second for the page to update."
ONLY_SAVED = "This is a replay, so the duty officer only answers what was asked in the saved run. Close the replay to ask something new."
UNREADABLE = "This incident file cannot be read. It was left unchanged."
EVERY_PANEL = ("numbers", "repair", "plan", "chart", "places", "gaps")


def plainly(answer: dict) -> dict:
    """The answer to a click. A refusal gets the sentence for people."""
    if answer["isError"]:
        code = answer["content"][0]["text"].split(":")[0]
        answer["content"][0]["text"] = PLAIN.get(code, "This did not work. Check the current state before you try again.")
    return answer


class Refused(Exception):
    """A plain sentence for the user."""


# What each tool did, in words for people, and what kind of work it is.
DID = {
    "search_tools": ("Search", "Searched for tools"),
    "create_incident": ("Incident", "Opened an incident"),
    "read_incident": ("Incident", "Reviewed the incident"),
    "update_incident": ("Incident", "Updated the incident"),
    "list_incidents": ("Incident", "Viewed saved incidents"),
    "delete_incident": ("Incident", "Requested to delete the incident"),
    "get_river_flow": ("Evidence", "Checked river levels"),
    "get_rainfall": ("Evidence", "Checked rainfall"),
    "rank_flood_places": ("Evidence", "Assessed the danger at each place"),
    "get_quake_facts": ("Evidence", "Reviewed the earthquake facts"),
    "get_shaking_by_city": ("Evidence", "Checked shaking intensity in each city"),
    "list_aftershocks": ("Evidence", "Checked the later earthquakes"),
    "rank_quake_areas": ("Evidence", "Ranked where to check first"),
    "get_detail": ("Evidence", "Examined one piece of evidence in detail"),
    "find_substitute_evidence": ("Evidence", "Searched for nearby evidence"),
    "record_field_report": ("Evidence", "Noted a field report"),
    "list_resources": ("Plan", "Checked crews and shelters"),
    "read_playbook": ("Plan", "Reviewed the playbook"),
    "create_plan": ("Plan", "Saved a response plan"),
    "assign_crew": ("Plan", "Updated a crew's assignment"),
    "check_plan": ("Plan", "Checked the plan"),
    "suggest_repairs": ("Plan", "Searched for ways to repair the plan"),
    "apply_repair": ("Plan", "Saved a repair as a new plan"),
    "compare_plans": ("Plan", "Compared the plans"),
    "choose_plan": ("Plan", "Selected a plan"),
    "submit_plan": ("Plan", "Submitted the plan for approval"),
    "open_dashboard": ("Dashboard", "Created the dashboard"),
}


def result(structured: dict) -> dict:
    return {"content": [], "structuredContent": structured}


def step(event: dict) -> dict:
    """One line of the tool log on the page: which tool, what for, and what came of it."""
    args, inner = event["args"], event["tool"] == "call_tool"
    said = "" if event["ok"] else event["result"].split(". ")[0][:200]
    found = calls.answer_of(event) if event["ok"] else {}
    found = found if isinstance(found, dict) else {}
    if event["tool"] == "search_tools" and event["ok"]:
        said = ", ".join(t["name"] for t in found["open_now"]) or " ".join(c["why"] for c in found.get("closed_now", [])) or "nothing found"
    tool = str(args.get("name", "call_tool"))[:60] if inner else event["tool"]
    kind, did = DID.get(tool, ("Other", "Tried a tool that does not exist"))
    asked = str(args.get("query", ""))[:80]
    return {
        "tool": tool,
        "title": (f"{did}: {asked}" if asked else did) if event["ok"] else f"Refused: {tool}",
        "kind": kind,
        "ok": event["ok"],
        "gist": calls.gist(tool, args.get("arguments", {}) if inner else args, found) if event["ok"] else said,
    }


def lean(s: dict) -> dict:
    """A line without the call itself, which goes to the page only when somebody opens it."""
    return {k: v for k, v in s.items() if k not in ("event", "part", "asked")}


def groups(incident: dict | None, received: set[str], used: set[str]) -> dict[str, list[dict]]:
    """The tool packs for the page: which are open now and why, and which of their tools the AI has found and used."""
    out = {"open": [], "closed": []}
    for pack, (is_open, why) in stage.packs(incident).items():
        tools = [{"name": t, "state": "used" if t in used else "found" if t in received else "not found yet"} for t in stage.PACKS[pack]]
        count = planning.count(len(tools), "tool")
        out["open" if is_open else "closed"].append({"name": pack, "why": why[0].upper() + why[1:], "count": count, "tools": tools})
    return out


class Desk:
    """One page and its conversation. The incident itself lives in the MCP server."""

    def __init__(
        self,
        role: str,
        page: Client,
        ai: Client,
        model,
        logs: Path,
        secret: list[str],
        leader: Desk | None = None,
        rehearsal: tuple[Client, Client] | None = None,
    ):
        self.role, self.page, self.ai, self.model, self.logs, self.secret = role, page, ai, model, logs, secret
        self.real, self.rehearsal = (page, ai), rehearsal  # a replay has an MCP server of its own, so it never touches a saved incident
        self.replay: replay.Replay | None = None
        self.replays: dict[str, replay.Session] = {}
        self.heard = 0  # the last event of the coordinator that the observer page has shown
        self.kept: tuple = ()  # the conversation from before the replay
        self.key = secrets.token_urlsafe(24)
        self.event = 0  # goes up whenever anything on this page changes
        self.messages: list[dict] = []
        self.part = 0  # goes up when the user asks something, opens another incident or moves the clock
        self.placing = False  # the newest question still waits for its incident and day
        self.steps: list[dict] = []
        self.calls = 0  # counted for the tool log; never starts again, so that a late click cannot open another call
        self.looking_at = ""
        self.incident: str | None = None  # the incident that the AI worked on last
        self.show: dict | None = None  # the arguments of the last open_dashboard
        self.main: dict | None = None
        self.revision: int | None = None
        self.clock = ""
        self.received: set[str] = set()
        self.used: set[str] = set()
        self.incident_now: dict | None = None  # as the last poll saw it
        self.saved: dict = {}  # the incidents to choose from while none is open
        self.leader = leader  # the observer page shows what the coordinator looks at
        self.followed: dict | None = None
        self.changing = False  # a click is on its way to the server; "Next day" can take some seconds
        self.task: asyncio.Task | None = None
        self.lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return bool(self.task and not self.task.done())

    def say(self, speaker: str, text: str, part: int | None = None) -> None:
        """An answer names the part of its question: the page may have moved on in the meantime."""
        part = self.part if part is None else part
        same = next((m for m in reversed(self.messages) if m["part"] == part), {"at": None, "about": ""})
        self.messages.append({"who": speaker, "text": text, "part": part, "at": same["at"], "about": same["about"]})
        self.event += 1

    def place_messages(self, incident: dict) -> None:
        """The question that is being answered belongs to the incident and the day that it ends with. After that nothing moves it."""
        at, about = (incident["id"], incident["clock"]), f"{incident['title']}, {planning.day(incident['clock'])}"
        for m in self.messages:
            if m["part"] == self.part and m["at"] != at:
                m |= {"at": at, "about": about}
                self.event += 1

    def log(self) -> list[dict]:
        """The last calls, by request. The newest request comes first, and its calls stand in the order of the work."""
        requests: dict[int, dict] = {}
        for s in self.steps[-CALLS:]:
            requests.setdefault(s["part"], {"asked": s["asked"], "calls": []})["calls"].append(lean(s))
        return list(requests.values())[::-1]

    def played(self) -> tuple[list[dict], bool]:
        """The steps of the replay on this page, and whether it runs. They are the coordinator's, also on the observer page.
        Nothing, when the coordinator has closed it or plays another one and this page has not heard of it yet."""
        whose = self.leader or self
        return (whose.steps, whose.running) if self.replay and whose.replay is self.replay else ([], False)

    def look_at(self, args: dict) -> dict:
        """One call of the log with its parameters and its result, or the one before or after it."""
        steps = self.played()[0] if args.get("work") is True else self.steps
        at = next((n for n, s in enumerate(steps) if s["n"] == args.get("n")), None)
        at = None if at is None or args.get("move") not in (-1, 0, 1) else at + args["move"]
        if at is None or not 0 <= at < len(steps):
            raise Refused("This call is no longer in the log.")
        s = steps[at]
        about = panels.plain({"title": s["title"], "tool": s["tool"]})
        return {
            "about": about,
            "view": calls.details(s, at, len(steps), panels.plain, panels.SAY, args.get("work") is True).to_json()["view"],
        }

    def talk(self) -> list[dict]:
        """The last messages. The first one about an incident or a day also says so; two incidents may have the same name."""
        last = self.messages[-20:]
        return [
            {"who": m["who"], "text": m["text"], "about": m["about"] if m["at"] != before["at"] else ""}
            for before, m in zip([{"at": None}, *last], last, strict=False)
        ]

    def rehearse(self, new: replay.Replay | None) -> None:
        """Begin a replay, or end it. Its conversation stays apart, so the real AI never hears of it.
        The observer page keeps its own: nobody can ask there during a replay, and an answer from before may still arrive."""
        if not self.leader:
            if new and not self.replay:
                self.kept = self.messages, self.steps, self.received, self.used
            if new:
                self.messages, self.steps, self.received, self.used = [], [], set(), set()
            elif self.replay:
                self.messages, self.steps, self.received, self.used = self.kept
        self.replay = new
        self.page, self.ai = self.rehearsal if new else self.real

    async def call(self, name: str, args: dict, page: Client | None = None) -> dict:
        """One call from the page to the MCP server, with the rights of this page. The answer has the MCP form."""
        r = await (page or self.page).call_tool(name, args, raise_on_error=False)
        return {
            "content": [{"type": "text", "text": b.text} for b in r.content if b.type == "text"] if r.is_error else [],
            "isError": bool(r.is_error),
        } | ({"structuredContent": r.structured_content} if isinstance(r.structured_content, dict) else {})

    async def tool(self, name: str, args: dict) -> dict:
        if name not in PAGE_MAY_CALL:
            raise Refused("This page is not allowed to use this tool.")
        if name == "poll_desk":
            return result(await self.news(args))
        if name == "stop_run":
            if self.running:
                self.task.cancel()
            return result({})
        if name == "show_call":
            return result(self.look_at(args))
        if name == "show_panel":  # a look changes nothing, so it never has to wait
            return plainly(await self.call(name, args))
        self.free()
        if name == "open_incident":
            if self.leader:
                raise Refused("This page shows what the coordinator opens.")
            self.part += 1
            self.rehearse(None)
            self.open(args.get("incident_id") or None)
            return result({})
        if name == "start_replay":
            if self.leader:
                raise Refused("This page shows what the coordinator opens.")
            saved = self.replays.get(args["replay"]) if isinstance(args.get("replay"), str) else None
            if not saved or not self.rehearsal:
                raise Refused("This saved run is no longer available. Reload the page.")
            self.rehearse(replay.Replay(saved, panels.FAST if args.get("fast") is True else 1))
            self.open(None)
            return result(await self.message(self.replay.next))
        if name == "ask":  # a button about an incident: it names the incident, so a late click cannot be about another one, or about none
            if not isinstance(args.get("text"), str) or not self.show or args.get("incident_id") != self.show["incident_id"]:
                raise Refused(MOVED_ON)
            return result(await self.message(args["text"]))
        # A click in a tab that is behind. The observer page is left to the MCP server, which refuses it every change.
        if not self.leader and (not self.show or args.get("incident_id") != self.show["incident_id"]):
            raise Refused(MOVED_ON)
        self.changing = True
        self.part += name == "advance_clock"
        try:
            return plainly(await self.call(name, args))
        finally:
            self.changing = False

    @property
    def where(self) -> str:
        """What this page shows. The browser sends it back with each request, so that a late one is noticed."""
        return ("replay " if self.replay else "") + (self.show["incident_id"] if self.show else "")

    def free(self) -> None:
        """One change at a time, also with the page open in two tabs. So the incident cannot be switched while its clock moves."""
        if self.running or self.changing:
            raise Refused(WAIT if self.running else SAVING)

    def open(self, incident_id: str | None, headline: str = "") -> None:
        """Show an incident with everything there is, or go back to the list."""
        self.show = {"incident_id": incident_id, "headline": headline, "panels": list(EVERY_PANEL)} if incident_id else None
        self.main, self.revision, self.incident, self.looking_at, self.clock = None, None, incident_id, "", ""
        self.incident_now = None
        if not incident_id and not self.leader:
            self.replays = replay.offered(self.logs)
        self.event += 1

    async def news(self, args: dict) -> dict:
        """What changed since the page last looked. Panels are drawn again only when the incident or the conversation changed."""
        async with self.lock:
            if self.leader and (self.leader.show is not self.followed or self.leader.replay is not self.replay):
                if self.leader.replay is not self.replay:
                    self.rehearse(self.leader.replay)
                self.followed = show = self.leader.show
                self.part += 1
                self.open(show and show["incident_id"])
                self.show = show
            if self.replay and self.leader and self.leader.event != self.heard:  # the progress of the replay is the coordinator's
                self.heard, self.event = self.leader.event, self.event + 1
            if not self.show:
                seen = await self.call("poll_desk", {}, self.real[0])
                if not seen["isError"] and seen["structuredContent"] != self.saved:
                    self.saved, self.event = seen["structuredContent"], self.event + 1
            if show := self.show:  # the AI may show something else while this waits; then these answers are dropped
                seen = await self.call("poll_desk", {"incident_id": show["incident_id"]})
                incident = seen.get("structuredContent", {}).get("incident")
                if seen["isError"] and self.show is show:
                    gone = seen["content"][0]["text"].startswith("NO_INCIDENT")
                    self.open(None)
                    self.say("Storm Desk", "This incident was deleted." if gone else UNREADABLE)
                elif incident and self.show is show and (incident["revision"] != self.revision or self.main is None):
                    if self.revision and incident["revision"] != self.revision:  # the headline was about an older state
                        self.show = show = show | {"headline": ""}  # then the page writes one from the file
                    drawn = await self.call("open_dashboard", show)
                    if drawn["isError"] and self.show is show:  # a file with the right form and something wrong inside
                        self.open(None)
                        self.say("Storm Desk", UNREADABLE)
                    elif self.show is show:
                        self.main, self.revision, self.clock = drawn["structuredContent"]["view"], incident["revision"], incident["clock"]
                        self.event += 1
                if self.show is show:
                    self.incident_now = incident
                    if incident and self.placing:
                        self.place_messages(incident)
                        self.placing = self.running
            if args.get("seen") == self.event:
                return {"event": self.event}
            steps, running = self.played()
            out = {
                "event": self.event,
                "main": self.main,
                "desk": {
                    "event": self.event,
                    "where": self.where,
                    "incident_id": self.show["incident_id"] if self.show else None,
                    "revision": self.revision,
                    "clock": self.clock,
                    "messages": self.talk(),
                    "log": self.log(),
                    "more_calls": max(0, len(self.steps) - CALLS),
                    "last_call": self.steps[-1]["n"] if self.steps else 0,
                    "last_work": steps[-1]["n"] if steps else 0,
                    "work": [lean(s) for s in steps[-10:]],  # the same in the order of the work, for the page while there is no dashboard
                    "running": self.running,
                    "ai": bool(self.model),
                    "replay": self.replay and self.replay.about | {"running": running},
                    "replays": [s.about for s in self.replays.values()],
                    "saved": self.saved.get("incidents", []),
                    "damaged": self.saved.get("damaged_files", []),
                    "received": len(self.received) + 3,
                    "packs": groups(self.incident_now if self.show else None, self.received, self.used),
                },
            }
            item = args.get("item")
            if (show := self.show) and isinstance(item, str) and item:
                part = await self.call("show_panel", {"incident_id": show["incident_id"], "kind": "place", "item": item})
                if not part["isError"] and self.show is show:
                    out |= {"detail": part["structuredContent"]["view"], "item": item}
            return out

    async def message(self, text: str, where: str | None = None) -> dict:
        text = text.strip()
        if not text:
            raise Refused("Write something first.")
        if len(text) > MAX_TEXT:
            raise Refused(f"This has {len(text)} characters. Please use at most {MAX_TEXT}.")
        self.free()
        saved = (self.leader or self).replay  # of the coordinator: the observer page notices a replay only at its next poll
        if saved and (self.leader or text != saved.next):
            raise Refused(ONLY_SAVED)
        late = where is not None and where != self.where  # another tab closed the replay or opened something else
        if self.leader:  # the browser may still show the incident from before the coordinator went on
            now, here = self.leader.show, self.show
            late |= (now and now["incident_id"]) != (here and here["incident_id"]) or bool(here and not self.incident_now)
            late |= self.replay is not None
        if late:
            raise Refused(MOVED_ON)
        if saved:
            saved.begin()
        self.part += 1
        self.say("You", text)
        if self.leader and self.incident_now:  # an observer only asks, and the coordinator may go on meanwhile
            self.place_messages(self.incident_now)
        self.placing = not self.leader
        if not self.model and not self.replay:
            self.say("Storm Desk", "There is no Gemini key, so the duty officer cannot answer.")
            return {}
        self.task = asyncio.create_task(self.work(text))
        return {}

    async def work(self, text: str) -> None:
        def heard(event: dict) -> None:
            if event["event"] == "tool":
                self.calls += 1
                self.steps.append(step(event) | {"n": self.calls, "part": part, "asked": text, "event": event})
                if event["ok"]:
                    self.used.add(self.steps[-1]["tool"])
            elif event["event"] == "received":
                self.received |= set(event["tools"])
            self.event += 1

        def shown(args: dict) -> None:
            if self.leader and args["incident_id"] != self.incident:
                return  # the observer page stays with the coordinator's incident
            if self.show and self.show["incident_id"] != args["incident_id"]:
                self.looking_at, self.incident_now = "", None
            self.show, self.main, self.revision, self.incident = args, None, None, args["incident_id"]

        def touched(incident_id: str) -> None:
            self.incident = incident_id

        log, part = None, self.part
        try:
            log = agent.RunLog(None if self.replay else self.logs, self.secret, heard)
            about = agent.context(self.incident, self.looking_at, self.messages[:-1][-6:])
            answer = await agent.run_agent(self.ai, self.replay or self.model, text, log, about, shown, touched)
        except asyncio.CancelledError:
            if log:
                log.add("stopped")
            answer = "You stopped this. The last change may or may not have been saved. The dashboard shows what is there. If it is empty, ask for the list of incidents."
        except Exception as e:  # such as a full disk: the log cannot be written
            print(f"{type(e).__name__} during a run", file=sys.stderr)
            answer = "Something went wrong on this computer, so I stopped. The terminal shows what happened."
        if self.incident and (self.show is None or self.show["incident_id"] != self.incident):  # the AI ended before it showed its work
            self.open(self.incident, "This is what has been saved so far")
        self.task = None
        self.say("Duty officer", answer, part)

    async def context(self, text: str, where: str | None = None) -> dict:
        """What the user looks at. The text names its incident: this one may come late, when another one is open."""
        text = text.strip()[:200]
        if (where is None or where == self.where) and (not text or (self.show and self.show["incident_id"] in text)):
            self.looking_at = text
        return {}


# ---------- the MCP server, as a child process ----------
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def desk_server(data: Path, **more: str):
    """Start the MCP server and connect once for each role. It gets only what it needs, so never the Gemini key."""
    port, tokens = free_port(), {r: secrets.token_urlsafe(32) for r in ROLES}
    env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "DESK_SOURCES") if k in os.environ}
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(HERE / "desk_server.py"),
        "--port",
        str(port),
        env=env | {"DESK_TOKENS": json.dumps(tokens), "DESK_DATA": str(data), "FASTMCP_ENV_FILE": os.devnull} | more,
    )
    try:
        for _ in range(150):
            if process.returncode is not None:
                raise RuntimeError("The Storm Desk MCP server stopped while starting. See its message above.")
            with contextlib.suppress(OSError):
                (await asyncio.open_connection("127.0.0.1", port))[1].close()
                break
            await asyncio.sleep(0.1)
        async with contextlib.AsyncExitStack() as stack:
            yield (
                {
                    r: await stack.enter_async_context(Client(f"http://127.0.0.1:{port}/mcp", auth=t, timeout=agent.TOOL_SECONDS))
                    for r, t in tokens.items()
                },
                list(tokens.values()),
            )
    finally:
        if process.returncode is None:
            process.terminate()
            await process.wait()


# ---------- the web server ----------
HOST_POLICY = "default-src 'self'; style-src 'unsafe-inline'; font-src data:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
# The app runs in a sandbox of its own: no cookies, no storage, no network. Everything goes through the host page.
APP_POLICY = "sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; worker-src blob:; form-action 'none'; frame-ancestors 'self'"
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Storm Desk</title>
<style>html,body{margin:0;height:100%}iframe{display:block;border:0;width:100%;height:100%}
#wait{position:absolute;margin:40px;}LOADING_LOOK</style></head>
<body><p id="wait" role="status">Storm Desk is loading.<noscript> JavaScript is required.</noscript></p><iframe id="app" title="Storm Desk" sandbox="allow-scripts allow-forms"></iframe>
<script type="application/json" id="page">PAGE_DATA</script><script type="module" src="/host.js"></script></body></html>"""


def create_app(data: Path, logs: Path, model=None, key: str = "") -> Starlette:
    desks: dict[str, Desk] = {}

    def posted(handler):
        """Only our own pages may act: each knows its key, and other websites do not. The key also says which page it is."""

        async def endpoint(request):
            given, origin = request.headers.get("x-page-key", "").encode(), request.headers.get("origin")
            desk = next((d for d in desks.values() if hmac.compare_digest(given, d.key.encode())), None)
            if desk is None or (origin and origin != f"{request.url.scheme}://{request.headers.get('host')}"):
                return JSONResponse({"message": "Storm Desk was restarted. Reload the page."}, status_code=403)
            raw = b""
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > 20_000:
                    return JSONResponse({"message": "This is too long."}, status_code=413)
            try:
                body = json.loads(raw)
                if not isinstance(body, dict):
                    raise ValueError
                return JSONResponse(await handler(desk, body), headers={"Cache-Control": "no-store"})
            except (ValueError, RecursionError):
                return JSONResponse({"message": "The page sent something that cannot be read. Reload the page."}, status_code=400)
            except Refused as e:
                return JSONResponse({"message": str(e)}, status_code=409)
            except Exception as e:
                print(f"{type(e).__name__} while answering the page", file=sys.stderr)
                return JSONResponse(
                    {"message": "The Storm Desk server did not respond. Check the terminal where it is running."}, status_code=502
                )

        return endpoint

    async def tool(desk: Desk, body: dict) -> dict:
        name, args = body.get("name"), body.get("arguments")
        if not isinstance(name, str) or not isinstance(args, dict):
            raise ValueError
        return await desk.tool(name, args)

    def text_to(method: str):
        async def handler(desk: Desk, body: dict) -> dict:
            if not isinstance(body.get("text"), str):
                raise ValueError
            return await getattr(desk, method)(body["text"], body.get("where"))

        return handler

    def page(role: str):
        async def endpoint(request):
            desk = desks[role]
            home = await desk.call("desk_home", {})
            safe = json.dumps({"key": desk.key, "home": home}).replace("<", "\\u003c")
            return HTMLResponse(
                PAGE.replace("LOADING_LOOK", theme.LOADING).replace("PAGE_DATA", safe),
                headers={"Cache-Control": "no-store", "Content-Security-Policy": HOST_POLICY},
            )

        return endpoint

    async def renderer(request):
        return HTMLResponse(get_renderer_html(mode="bundled"), headers={"Cache-Control": "no-cache", "Content-Security-Policy": APP_POLICY})

    async def host_js(request):
        return FileResponse(HERE / "static" / "host.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        with tempfile.TemporaryDirectory(prefix="storm-desk-replay-") as folder:
            async with desk_server(data) as (clients, tokens), desk_server(Path(folder), DESK_SOURCES="recorded") as (again, more):
                hide = [key, *tokens, *more]
                leader = Desk(
                    "coordinator", clients["coordinator"], clients["agent"], model, logs, hide, None, (again["coordinator"], again["agent"])
                )
                leader.replays = replay.offered(logs)
                own = clients["observer"], again["observer"]
                desks["coordinator"] = leader
                desks["observer"] = Desk("observer", own[0], own[0], model, logs, hide, leader, (own[1], own[1]))
                app.state.desks, app.state.clients = desks, clients
                yield
                for d in desks.values():
                    if d.task:
                        d.task.cancel()

    return Starlette(
        routes=[
            Route("/", page("coordinator")),
            Route("/observer", page("observer")),
            Route("/app", renderer),
            Route("/host.js", host_js),
            Route("/ui/tool", posted(tool), methods=["POST"]),
            Route("/ui/message", posted(text_to("message")), methods=["POST"]),
            Route("/ui/context", posted(text_to("context")), methods=["POST"]),
        ],
        middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])],
        lifespan=lifespan,
    )


def main() -> int:
    ask = argparse.ArgumentParser(description="Open Storm Desk in a browser.")
    ask.add_argument("--port", type=int, default=8980)
    ask.add_argument("--data", type=Path, default=HERE / "data" / "incidents")
    ask.add_argument("--logs", type=Path, default=HERE / "logs")
    a = ask.parse_args()
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            print(f"Port {a.port} is already in use. Close the other program, or add --port {a.port + 1}.", file=sys.stderr)
            return 2
    key = os.environ.get("GEMINI_API_KEY", "")
    model = agent.GeminiModel(os.environ.get("GEMINI_MODEL") or agent.MODEL, key) if key else None
    print(
        f"\nStorm Desk: open http://127.0.0.1:{a.port}\nObserver page: http://127.0.0.1:{a.port}/observer\nPress Ctrl+C to stop.\n"
        + ("" if key else "GEMINI_API_KEY is missing, so the duty officer cannot answer.\n")
    )
    uvicorn.run(create_app(a.data.resolve(), a.logs, model, key), host="127.0.0.1", port=a.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
