"""A pretend Gemini that plays one fixed story, so that the page can be tried without a key and without cost.

Run it:  uv run python tests/scripted.py --port 8981
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from google.genai import types

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["DESK_SOURCES"] = "recorded"
import studio


class Scripted:
    """The first request opens the Kerala incident; one with "earthquake" in it opens the Kathmandu incident. "later" frees a boat after a few seconds, as if something changed while
    the user is typing. "silent" opens another incident
    and ends without a dashboard. Every other request repeats what the model was told about the page."""

    name = "scripted"

    def __init__(self):
        self.incident = None

    async def ask(self, contents, tools, log):
        last = contents[-1].parts[0]
        if last.text and (self.incident is None or last.text.startswith("silent") or "earthquake" in last.text):
            self.step, self.silent, self.quake = 0, last.text.startswith("silent"), "earthquake" in last.text
        elif last.text and last.text.startswith("later"):
            await asyncio.sleep(6)
            self.step = 99
            return self.reply(
                call=(
                    "call_tool",
                    {
                        "name": "assign_crew",
                        "arguments": {
                            "incident_id": self.incident,
                            "base_revision": self.revision,
                            "plan": "1",
                            "crew": "boat-2",
                            "place": None,
                        },
                    },
                )
            )
        elif last.text:
            return self.reply(text=f"I was told: {last.text}")
        else:
            answer = last.function_response.response
            data = json.loads(answer["result"]) if answer.get("result", "").startswith("{") else {}
            self.incident, self.revision = data.get("incident_id", self.incident), data.get("revision", getattr(self, "revision", 1))
            self.step += 1
        run = lambda tool, **a: ("call_tool", {"name": tool, "arguments": a})
        changes = {"incident_id": self.incident, "base_revision": getattr(self, "revision", 1)}
        story = [
            ("search_tools", {"query": "open incident"}),
            run("create_incident", place="Kerala", date="2018-08-14", goal="Reach the places in danger first"),
            run("rank_flood_places", **changes),
            run(
                "create_plan",
                **changes,
                name="First response",
                actions=[{"crew": "boat-1", "place": "aluva"}, {"crew": "boat-2", "place": "chalakudy"}],
            ),
            (
                "open_dashboard",
                {
                    "incident_id": self.incident,
                    "headline": "Two places are above their high level",
                    "panels": ["numbers", "chart", "places", "plan", "gaps"],
                },
            ),
        ]
        if self.quake:
            story = [
                ("search_tools", {"query": "open incident"}),
                run("create_incident", place="Kathmandu", date="2015-04-25", goal="Look first where it is worst"),
                run("rank_quake_areas", **changes),
                (
                    "open_dashboard",
                    {
                        "incident_id": self.incident,
                        "headline": "Look first in Kathmandu, Patan and Kirtipur",
                        "panels": ["numbers", "places", "chart", "gaps"],
                    },
                ),
            ]
        if self.silent:
            story = story[:3]
        return self.reply(call=story[self.step]) if self.step < len(story) else self.reply(text="Done.")

    @staticmethod
    def reply(text=None, call=None):
        part = types.Part(text=text) if text else types.Part(function_call=types.FunctionCall(name=call[0], args=call[1]))
        return SimpleNamespace(
            candidates=[SimpleNamespace(content=types.Content(role="model", parts=[part]), finish_reason=None)],
            usage_metadata=None,
            prompt_feedback=None,
        )


if __name__ == "__main__":
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=8981)
    with tempfile.TemporaryDirectory() as folder:
        uvicorn.run(
            studio.create_app(Path(folder) / "incidents", Path(folder) / "logs", Scripted()),
            host="127.0.0.1",
            port=ask.parse_args().port,
            log_level="warning",
        )
