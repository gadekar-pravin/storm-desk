"""Play saved runs again. The answers of Gemini come from the log; the tools really run, on recorded evidence and in a folder of their own.

A log holds every reply of the model and every tool result. So a replay needs no key and no call to Gemini, and it can check itself: when a tool
answers differently than in the log, the replay stops and says so.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from google.genai import types

import agent
import planning

FOLDER = Path(__file__).parent / "replays"  # the runs that come with Storm Desk
START = {"search_tools", "call_tool", "open_dashboard"}
NEWEST, FILES = 3, 60  # how many of the user's own replays are offered, and how many logs are searched for them
LARGEST = 1_000_000  # bytes; a long run has about 40,000
AN_ID = re.compile(r"\b[a-z][a-z-]*-[0-9a-f]{8}\b")  # made anew each time: of an incident or of a request for approval
# Where the evidence came from, a fingerprint over the ids, and hints in words. None of them is a fact that the run builds on.
UNCOMPARED = {"data", "recorded_on", "warning", "fingerprint", "next"}


@dataclass
class Session:
    """The runs of one incident, in order, as they were saved."""

    id: str
    day: str
    runs: list[list[dict]] = field(default_factory=list)

    @property
    def about(self) -> dict:
        """One line for the start page."""
        seconds = round(sum(run[-1]["t"] for run in self.runs))
        return {
            "id": self.id,
            "title": self.runs[0][0]["text"].split(":")[0][:60],
            "day": self.day,
            "size": f"{planning.count(len(self.runs), 'request')}, {seconds} seconds with Gemini",
        }


def text(*values) -> bool:
    return all(isinstance(v, str) for v in values)


def fits(e: dict) -> bool:
    """One line of a log, with everything that a replay reads from it."""
    if not isinstance(e["t"], int | float) or not 0 <= e["t"] < 3600:  # also without NaN and Infinity
        return False
    if e["event"] == "tool":
        return text(e["tool"], e["result"]) and isinstance(e["ok"], bool) and isinstance(e["args"], dict)
    if e["event"] == "model":
        return text(e["text"], e["ended"] or "") and all(text(c["tool"]) and isinstance(c["args"], dict) for c in e["calls"])
    return text(e["event"])


def events(path: Path) -> tuple[list[dict], bool]:
    """A run of the page, and whether it can be played: not one that was stopped, had other tools at the start, or has a damaged file."""
    run = []
    try:
        if not path.is_file() or path.stat().st_size > LARGEST:
            return [], False
        for line in path.read_text(encoding="utf-8").splitlines():
            run.append(json.loads(line))  # one by one, so that the first is known when a later one is damaged
        first = run[0]
        if not (first["event"] == "prompt" and text(first["text"], first["context"])):
            return [], False
        whole = run[-1]["event"] == "answer" and text(run[-1]["text"]) and set(first["tools"]) == START
        return run, whole and all(fits(e) for e in run) and any(e["event"] == "model" for e in run)
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        return run[:1] if run and isinstance(run[0], dict) and text(run[0].get("context")) else [], False


def created(run: list[dict]) -> str | None:
    """The incident that a run opened."""
    made = (e["result"] for e in run if e["event"] == "tool" and e["ok"] and e["args"].get("name") == "create_incident")
    return next((m[0] for r in made if (m := AN_ID.search(r))), None)


def day_of(path: Path) -> str:
    day = datetime.strptime(path.name[4:12], "%Y%m%d")
    return f"{day.day} {day:%B %Y}"


def sessions(folder: Path) -> list[Session]:
    """The saved runs in a folder. A run about an incident belongs to the run that opened it."""
    found: dict[str, Session] = {}
    over = set()  # after a run that cannot be played, the later ones about that incident would not fit
    for path in sorted(folder.glob("run_*.jsonl"))[-FILES:]:
        try:
            day = day_of(path)
        except ValueError:
            continue
        run, plays = events(path)
        if not run:
            continue
        asked = AN_ID.search(run[0]["context"].split(". ")[0])
        if asked and not plays:
            over.add(asked[0])
        elif asked and asked[0] in found and asked[0] not in over:
            found[asked[0]].runs.append(run)
        elif not asked and plays and (opened := created(run)):
            found[opened] = Session(opened, day, [run])
    return list(found.values())


def offered(own: Path) -> dict[str, Session]:
    """What the start page offers: the runs that come with Storm Desk, the longest first, then the newest of the user's own."""
    ours = sorted(sessions(FOLDER), key=lambda s: -len(s.runs))
    return {s.id: s for s in ours + sessions(own)[: -NEWEST - 1 : -1]}


def facts(value):
    """A tool result without what may differ."""
    if isinstance(value, dict):  # of a pack counts whether it is open, not the words of the reason
        return {
            k: {p: why.split(":")[0] for p, why in v.items()} if k == "packs" else facts(v) for k, v in value.items() if k not in UNCOMPARED
        }
    return [facts(v) for v in value] if isinstance(value, list) else value


class Replay:
    """Stands in for Gemini. It gives the replies of the saved run, with the ids of this incident, at the pace of the saved run or faster."""

    name = "replay"

    def __init__(self, session: Session, pace: float = 1):
        self.session, self.pace = session, pace  # 1: as fast as Gemini was
        self.left = list(session.runs)
        self.replies: list[tuple[float, dict, list[dict]]] = []  # how long it took, the reply, and the tool results before it
        self.ids: dict[str, str] = {}  # as in the log -> as it is now
        self.answer, self.state = "", "ready"
        self.at, self.of = 0, 1  # steps done in this run, and all of them; the last one is the answer

    @property
    def next(self) -> str:
        """The request that the saved run continues with."""
        return self.left[0][0]["text"] if self.left and self.state == "ready" else ""

    @property
    def about(self) -> dict:
        state = "ended" if self.state == "ready" and not self.left else self.state
        return {
            "day": self.session.day,
            "next": self.next,
            "clock": self.next.startswith("The clock moved to"),
            "state": state,
            "at": self.at,
            "of": self.of,
            "percent": round(100 * self.at / self.of),
        }

    def begin(self) -> None:
        run = self.left.pop(0)
        self.replies, results, since = [], [], 0.0
        for e in run[1:]:
            if e["event"] == "model":
                self.replies.append((e["t"] - since, e, results))
                results = []
            elif e["event"] == "tool":
                results.append(e)
            if e["event"] in ("model", "tool"):  # the wait for a busy model belongs to its next reply
                since = e["t"]
        self.answer, self.state = run[-1]["text"], "stopped"  # until the end is reached
        self.at, self.of = 1, 1 + sum(e["event"] == "tool" for e in run)

    def now(self, value):
        """Something from the log with the ids of today."""
        return json.loads(AN_ID.sub(lambda m: self.ids.get(m[0], m[0]), json.dumps(value, ensure_ascii=False)))

    def same(self, saved: dict, response: dict) -> bool:
        """Does the tool answer as it did in the saved run?"""
        ok, new, old = "result" in response, response.get("result", response.get("error", "")), saved["result"]
        if ok != saved["ok"]:
            return False
        if not ok:
            return new.split(":")[0] == old.split(":")[0]
        if saved["args"].get("name") == "list_incidents":  # the others are not part of this run
            return True
        try:
            if saved["tool"] == "search_tools":  # the descriptions may have become clearer since
                return {t["name"] for t in json.loads(new)["open_now"]} == {t["name"] for t in json.loads(old)["open_now"]}
            for was, is_now in zip(AN_ID.findall(old), AN_ID.findall(new), strict=False):
                self.ids.setdefault(was, is_now)
            new, old = json.loads(new), json.loads(old)
        except (ValueError, LookupError, TypeError):
            return new == self.now(old)
        return facts(new) == facts(self.now(old))

    async def ask(self, contents: list, tools: list, log) -> SimpleNamespace:
        if not self.replies:
            raise agent.Unfinished(self.now(self.answer))  # the saved run ended here too, with a problem
        waited, reply, results = self.replies.pop(0)
        self.at = min(self.at + len(results), self.of)
        given = [p.function_response.response for p in contents[-1].parts if p.function_response]
        if len(results) != len(given):
            raise agent.Unfinished("This saved run is not complete, so the replay stopped here. Close it and choose another run.")
        for saved, response in zip(results, given, strict=True):
            if not self.same(saved, response):
                tool = saved["args"].get("name") if saved["tool"] == "call_tool" else saved["tool"]
                raise agent.Unfinished(
                    f"The replay stopped here because {tool} did not respond as it did in the saved run. Either a click changed the incident, or the tools or the evidence have changed since then. Start the replay again or close it."
                )
        await asyncio.sleep(max(0.0, waited) / self.pace)
        calls = [types.Part(function_call=types.FunctionCall(name=c["tool"], args=self.now(c["args"]))) for c in reply["calls"]]
        said = [types.Part(text=self.now(reply["text"]))] if reply["text"] else []
        if not self.replies and said and not calls:
            self.state = "ready"
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(content=types.Content(role="model", parts=said + calls), finish_reason=SimpleNamespace(name=reply["ended"]))
            ],
            usage_metadata=SimpleNamespace(prompt_token_count=reply.get("tokens_in"), total_token_count=reply.get("tokens_total")),
            prompt_feedback=None,
        )
