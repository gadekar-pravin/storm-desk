"""What does the tool search cost or save? The same request twice: with search, and with all 26 definitions up front.

Run it:  uv run python scripts/compare.py --logs logs/step-7      (needs GEMINI_API_KEY; both runs use the recorded copies)
Everything else is equal: model, server, guard, request, data. One pair is an example, not a statistic.
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["DESK_SOURCES"] = "recorded"
import agent
import desk_server as tools
import stage
import studio

PROMPT = "Kerala, 14 August 2018: the rivers are rising after days of heavy rain. Open an incident, find out which places are in danger, save a response plan, and show me the dashboard."
RULES = agent.SYSTEM
SEARCH = RULES[RULES.index("- You start with three tools.") : RULES.index("- Several searches")]
UP_FRONT = "- You have all tools. Some are closed until the incident is ready for them; the refusal says what is missing.\n"


class AllUpFront:
    """The same connection, but the model gets every definition at once and calls each tool by its name."""

    def __init__(self, client):
        self.client, self.call_tool = client, client.call_tool

    async def list_tools(self):
        every = [t.to_mcp_tool() for t in await tools.mcp.local_provider.list_tools()]
        return [t for t in every if t.name in stage.PACK_OF or t.name == "open_dashboard"]


def saved(folder: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")]


async def one(way: str, model, logs: Path, key: str) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        async with studio.desk_server(Path(folder)) as (clients, tokens):
            log = agent.RunLog(logs, [key, *tokens])
            client = clients["agent"] if way == "search" else AllUpFront(clients["agent"])
            given = await client.list_tools()
            if way == "up-front":
                agent.SYSTEM = RULES.replace(SEARCH, UP_FRONT).replace(" (not through call_tool)", "")
            answer = await agent.run_agent(client, model, PROMPT, log)
            files = saved(Path(folder))
    if not files or not any(e["event"] == "model" for e in log.events):
        raise SystemExit(f"The run did not work, so nothing is compared: {answer}")
    asked, used = [e for e in log.events if e["event"] == "model"], [e for e in log.events if e["event"] == "tool"]
    plan = stage.chosen(files[0]) if files else None
    for end in (".jsonl", ".md"):
        log.path.with_suffix(end).rename(logs / f"compare-{way}{end}")
    return {
        "way": way,
        "definitions up front": len(given),
        "characters of definitions": sum(len(t.model_dump_json(include={"name", "description", "input_schema"})) for t in given),
        "model calls": len(asked),
        "tool calls": len(used),
        "refused": sum(not e["ok"] for e in used),
        "tokens in, first call": asked[0]["tokens_in"],
        "tokens in, all calls": sum(e["tokens_in"] or 0 for e in asked),
        "tokens in and out": sum(e["tokens_total"] or 0 for e in asked),
        "seconds": log.events[-1]["t"],
        "people moved": sum(a["people"] for a in plan["actions"]) if plan else "no plan",
        "dashboard shown": any(e["tool"] == "open_dashboard" and e["ok"] for e in used),
        "answer": answer,
    }


async def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--logs", type=Path, required=True)
    logs, key = ask.parse_args().logs, os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise SystemExit("GEMINI_API_KEY is missing. Set it, then try again.")
    logs.mkdir(parents=True, exist_ok=True)
    model = agent.GeminiModel(os.environ.get("GEMINI_MODEL") or agent.MODEL, key)
    found = [await one(way, model, logs, key) for way in ("search", "up-front")]
    (logs / "compare.json").write_text(
        json.dumps({"model": model.name, "prompt": PROMPT, "runs": found}, indent=2, ensure_ascii=False) + "\n"
    )
    for name in found[0]:
        print(f"{name:26} {found[0][name]!s:>12} {found[1][name]!s:>12}" if name != "answer" else "")


if __name__ == "__main__":
    asyncio.run(main())
