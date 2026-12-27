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
import stage
import theme

HERE = Path(__file__).parent
ROLES = ("observer", "agent", "coordinator")
PAGE_MAY_CALL = {
    "poll_desk",
    "stop_run",  # these two are answered here, like the poll; they are no MCP tools
    "open_incident",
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
WAIT = "The duty officer is still working. Wait for the answer, then send this again."
SAVING = "The last click is still being worked on. Wait a moment, then try again."


# What the user reads when a click is refused. The text for the model stays in the tool log.
PLAIN = {
    "CHANGED_MEANWHILE": "Something changed just before your click, so nothing was saved. Wait a second for the newest state, then try again.",
    "CHANGED_SINCE_SHOWN": "Something changed after this request was made, so it can no longer be approved. Nothing was done. Look at the current state, then ask for it again.",
    "ALREADY_DECIDED": "This request is no longer waiting for a decision. Nothing was changed.",
    "ALREADY_APPROVED": "This plan is already approved, and nothing changed since.",
    "HAS_CONFLICTS": "The plan has a conflict, so it cannot be submitted. Repair it first.",
    "NOT_OPEN_YET": "This is not possible in the current state of the incident. Nothing was changed.",
    "END_OF_EXERCISE": "This is the last day of the exercise. The clock did not move.",
    "SOURCE_FAILED": "There is no usable evidence for this step right now. Nothing was changed, and no value was made up. Try once more in a moment.",
    "BAD_ARGUMENTS": "This input is missing something, or it is too short or too long. Nothing was changed.",
    "READ_ONLY": "This page is read-only. Only the coordinator can change something.",
    "NO_INCIDENT": "This incident no longer exists.",
    "DAMAGED_FILE": "The file of this incident cannot be read. It was left as it is.",
    "BUSY": "Another change is being saved. Please try again.",
}
# The search shows most tools only when they are open, so the MCP client warns at every call that it does not know them.
logging.getLogger("client").addFilter(lambda r: "not listed by server" not in r.getMessage())
UNREADABLE = "The file of this incident cannot be read. It was left as it is."
EVERY_PANEL = ("numbers", "repair", "plan", "chart", "places", "gaps")


def plainly(answer: dict) -> dict:
    """The answer to a click. A refusal gets the sentence for people."""
    if answer["isError"]:
        code = answer["content"][0]["text"].split(":")[0]
        answer["content"][0]["text"] = PLAIN.get(code, "This did not work. Look at the current state before you try again.")
    return answer


class Refused(Exception):
    """A plain sentence for the user."""


def result(structured: dict) -> dict:
    return {"content": [], "structuredContent": structured}


def step(event: dict) -> dict:
    """One line of the tool log on the page: which tool, what for, and what came of it."""
    args, inner = event["args"], event["tool"] == "call_tool"
    said = "" if event["ok"] else event["result"].split(". ")[0][:200]
    if event["tool"] == "search_tools" and event["ok"]:
        found = json.loads(event["result"])
        said = ", ".join(t["name"] for t in found["open_now"]) or " ".join(c["why"] for c in found.get("closed_now", [])) or "nothing found"
    return {
        "tool": str(args.get("name", "call_tool"))[:60] if inner else event["tool"],
        "for": str(args.get("query", ""))[:80],
        "ok": event["ok"],
        "said": said,
    }


def tree(incident: dict | None, received: set[str], used: set[str]) -> list[dict]:
    """The tool packs for the page: what is open now and why, and which of the tools the AI has found and used."""
    nodes = [{"id": "always", "label": "Always visible: search_tools, call_tool, open_dashboard"}]
    for pack, (is_open, why) in stage.packs(incident).items():
        nodes.append({"id": pack, "label": f"{pack}, {'open' if is_open else 'closed'}: {why}"})
        nodes += [
            {"id": t, "label": f"{t}, {'used' if t in used else 'found' if t in received else 'not found yet'}", "parentId": pack}
            for t in stage.PACKS[pack]
        ]
    return nodes


class Desk:
    """One page and its conversation. The incident itself lives in the MCP server."""

    def __init__(self, role: str, page: Client, ai: Client, model, logs: Path, secret: list[str], leader: Desk | None = None):
        self.role, self.page, self.ai, self.model, self.logs, self.secret = role, page, ai, model, logs, secret
        self.key = secrets.token_urlsafe(24)
        self.event = 0  # goes up whenever anything on this page changes
        self.messages: list[dict] = []
        self.steps: list[dict] = []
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

    def say(self, speaker: str, text: str) -> None:
        self.messages.append({"who": speaker, "text": text})
        self.event += 1

    async def call(self, name: str, args: dict) -> dict:
        """One call from the page to the MCP server, with the rights of this page. The answer has the MCP form."""
        r = await self.page.call_tool(name, args, raise_on_error=False)
        return {
            "content": [{"type": "text", "text": b.text} for b in r.content if b.type == "text"] if r.is_error else [],
            "isError": bool(r.is_error),
        } | ({"structuredContent": r.structured_content} if isinstance(r.structured_content, dict) else {})

    async def tool(self, name: str, args: dict) -> dict:
        if name not in PAGE_MAY_CALL:
            raise Refused("The page may not use this tool.")
        if name == "poll_desk":
            return result(await self.news(args))
        if name == "stop_run":
            if self.running:
                self.task.cancel()
            return result({})
        if name == "show_panel":  # a look changes nothing, so it never has to wait
            return plainly(await self.call(name, args))
        self.free()
        if name == "open_incident":
            if self.leader:
                raise Refused("This page shows what the coordinator opens.")
            self.open(args.get("incident_id") or None)
            return result({})
        # A click in a tab that is behind. The observer page is left to the MCP server, which refuses it every change.
        if not self.leader and (not self.show or args.get("incident_id") != self.show["incident_id"]):
            raise Refused("Another incident is open now, so nothing was changed. Wait a second for the page to follow.")
        self.changing = True
        try:
            return plainly(await self.call(name, args))
        finally:
            self.changing = False

    def free(self) -> None:
        """One change at a time, also with the page open in two tabs. So the incident cannot be switched while its clock moves."""
        if self.running or self.changing:
            raise Refused(WAIT if self.running else SAVING)

    def open(self, incident_id: str | None, headline: str = "") -> None:
        """Show an incident with everything there is, or go back to the list."""
        self.show = {"incident_id": incident_id, "headline": headline, "panels": list(EVERY_PANEL)} if incident_id else None
        self.main, self.revision, self.incident, self.looking_at, self.clock = None, None, incident_id, "", ""
        self.event += 1

    async def news(self, args: dict) -> dict:
        """What changed since the page last looked. Panels are drawn again only when the incident or the conversation changed."""
        async with self.lock:
            if self.leader and self.leader.show is not self.followed:
                self.followed = show = self.leader.show
                self.open(show and show["incident_id"])
                self.show = show
            if not self.show:
                seen = await self.call("poll_desk", {})
                if not seen["isError"] and seen["structuredContent"] != self.saved:
                    self.saved, self.event = seen["structuredContent"], self.event + 1
            if show := self.show:  # the AI may show something else while this waits; then these answers are dropped
                seen = await self.call("poll_desk", {"incident_id": show["incident_id"]})
                incident = seen.get("structuredContent", {}).get("incident")
                if seen["isError"] and self.show is show:
                    gone = seen["content"][0]["text"].startswith("NO_INCIDENT")
                    self.open(None)
                    self.say("Storm Desk", "This incident was deleted." if gone else UNREADABLE)
                elif incident and (incident["revision"] != self.revision or self.main is None):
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
            if args.get("seen") == self.event:
                return {"event": self.event}
            out = {
                "event": self.event,
                "main": self.main,
                "desk": {
                    "event": self.event,
                    "incident_id": self.show["incident_id"] if self.show else None,
                    "revision": self.revision,
                    "clock": self.clock,
                    "messages": self.messages[:-21:-1],  # the newest first, so that the box for typing stays in view
                    "steps": self.steps[:-31:-1],
                    "running": self.running,
                    "ai": bool(self.model),
                    "saved": self.saved.get("incidents", []),
                    "damaged": self.saved.get("damaged_files", []),
                    "received": len(self.received) + 3,
                    "packs": tree(self.incident_now if self.show else None, self.received, self.used),
                },
            }
            item = args.get("item")
            if (show := self.show) and isinstance(item, str) and item:
                part = await self.call("show_panel", {"incident_id": show["incident_id"], "kind": "place", "item": item})
                if not part["isError"] and self.show is show:
                    out |= {"detail": part["structuredContent"]["view"], "item": item}
            return out

    async def message(self, text: str) -> dict:
        text = text.strip()
        if not text:
            raise Refused("Write something first.")
        if len(text) > MAX_TEXT:
            raise Refused(f"This has {len(text)} characters. Please use at most {MAX_TEXT}.")
        self.free()
        self.say("You", text)
        if not self.model:
            self.say("Storm Desk", "There is no Gemini key, so the duty officer cannot answer.")
            return {}
        self.task = asyncio.create_task(self.work(text))
        return {}

    async def work(self, text: str) -> None:
        def heard(event: dict) -> None:
            if event["event"] == "tool":
                self.steps.append(step(event))
                if event["ok"]:
                    self.used.add(self.steps[-1]["tool"])
            elif event["event"] == "received":
                self.received |= set(event["tools"])
            self.event += 1

        def shown(args: dict) -> None:
            if self.leader and args["incident_id"] != self.incident:
                return  # the observer page stays with the coordinator's incident
            if self.show and self.show["incident_id"] != args["incident_id"]:
                self.looking_at = ""
            self.show, self.main, self.revision, self.incident = args, None, None, args["incident_id"]

        def touched(incident_id: str) -> None:
            self.incident = incident_id

        log = None
        try:
            log = agent.RunLog(self.logs, self.secret, heard)
            about = agent.context(self.incident, self.looking_at, self.messages[:-1][-6:])
            answer = await agent.run_agent(self.ai, self.model, text, log, about, shown, touched)
        except asyncio.CancelledError:
            if log:
                log.add("stopped")
            answer = "You stopped this. The last change may or may not have been saved. The dashboard shows what is there; if it is empty, ask for the list of incidents."
        except Exception as e:  # such as a full disk: the log cannot be written
            print(f"{type(e).__name__} during a run", file=sys.stderr)
            answer = "Something went wrong on this computer, so I stopped. The terminal shows what it was."
        if self.incident and (self.show is None or self.show["incident_id"] != self.incident):  # the AI ended before it showed its work
            self.open(self.incident, "This is what was saved so far")
        self.task = None
        self.say("Duty officer", answer)

    async def context(self, text: str) -> dict:
        self.looking_at = text.strip()[:200]
        return {}


# ---------- the MCP server, as a child process ----------
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def desk_server(data: Path):
    """Start the MCP server and connect once for each role. It gets only what it needs, so never the Gemini key."""
    port, tokens = free_port(), {r: secrets.token_urlsafe(32) for r in ROLES}
    env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "DESK_SOURCES") if k in os.environ}
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(HERE / "desk_server.py"),
        "--port",
        str(port),
        env=env | {"DESK_TOKENS": json.dumps(tokens), "DESK_DATA": str(data), "FASTMCP_ENV_FILE": os.devnull},
    )
    try:
        for _ in range(150):
            if process.returncode is not None:
                raise RuntimeError("The Storm Desk MCP server stopped at the start. Its message is above.")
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
<body><p id="wait" role="status">Storm Desk is loading.<noscript> It needs JavaScript.</noscript></p><iframe id="app" title="Storm Desk" sandbox="allow-scripts allow-forms"></iframe>
<script type="application/json" id="page">PAGE_DATA</script><script type="module" src="/host.js"></script></body></html>"""


def create_app(data: Path, logs: Path, model=None, key: str = "") -> Starlette:
    desks: dict[str, Desk] = {}

    def posted(handler):
        """Only our own pages may act: each knows its key, and other websites do not. The key also says which page it is."""

        async def endpoint(request):
            given, origin = request.headers.get("x-page-key", "").encode(), request.headers.get("origin")
            desk = next((d for d in desks.values() if hmac.compare_digest(given, d.key.encode())), None)
            if desk is None or (origin and origin != f"{request.url.scheme}://{request.headers.get('host')}"):
                return JSONResponse({"message": "Storm Desk was started again. Reload the page."}, status_code=403)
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
                return JSONResponse({"message": "The Storm Desk server did not answer. Check the terminal where it runs."}, status_code=502)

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
            return await getattr(desk, method)(body["text"])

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
        async with desk_server(data) as (clients, tokens):
            hide = [key, *tokens]
            desks["coordinator"] = Desk("coordinator", clients["coordinator"], clients["agent"], model, logs, hide)
            desks["observer"] = Desk("observer", clients["observer"], clients["observer"], model, logs, hide, desks["coordinator"])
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
