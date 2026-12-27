"""One request to the real Gemini without the page. Prints what happened, and saves the log.

Run it:  uv run python live.py "Kerala, 14 August 2018: ..."      (needs GEMINI_API_KEY)
Several requests in quotes are one conversation. The word next-day moves the clock, as the coordinator would.
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from fastmcp.exceptions import ToolError

import agent
from studio import HERE, desk_server


async def run(a: argparse.Namespace, key: str) -> int:
    model = agent.GeminiModel(os.environ.get("GEMINI_MODEL") or agent.MODEL, key)
    incident, said = None, []

    def touched(incident_id: str) -> None:
        nonlocal incident
        incident = incident_id

    async with desk_server(a.data.resolve()) as (clients, tokens):
        for text in a.requests:
            if text == "next-day":
                if not incident:
                    print("There is no open incident, so the clock cannot move.")
                    return 1
                about = {"incident_id": incident}
                try:
                    now = (await clients["coordinator"].call_tool("read_incident", about)).structured_content
                    await clients["coordinator"].call_tool("advance_clock", about | {"base_revision": now["revision"]})
                except ToolError as e:
                    print(f"The clock did not move. {e}")
                    return 1
                continue
            log = agent.RunLog(a.logs, [key, *tokens])
            answer = await agent.run_agent(
                clients["agent"],
                model,
                text,
                log,
                agent.context(incident, "", said[-6:]),
                lambda shown: touched(shown["incident_id"]),
                touched,
            )
            said += [{"who": "You", "text": text}, {"who": "Duty officer", "text": answer}]
            asked, tools = [e for e in log.events if e["event"] == "model"], [e for e in log.events if e["event"] == "tool"]
            print(f"\n> {text}\n")
            for e in tools:
                print(
                    f"  {'ok     ' if e['ok'] else 'REFUSED'} {e['args'].get('name') if e['tool'] == 'call_tool' else e['tool']} {str(e['args'].get('query', '')) or ''}{'' if e['ok'] else ' <- ' + e['result'][:160]}"
                )
            print(
                f"\n{answer}\n\n{len(asked)} model calls, {len(tools)} tool calls, {sum(e['tokens_in'] or 0 for e in asked)} tokens read, {log.events[-1]['t']} seconds. Log: {log.md}"
            )
    return 0


def main() -> int:
    ask = argparse.ArgumentParser(description="Ask the duty officer without the page.")
    ask.add_argument("requests", nargs="+")
    ask.add_argument("--data", type=Path, default=HERE / "data" / "incidents")
    ask.add_argument("--logs", type=Path, default=HERE / "logs")
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY is missing. Set it, then try again.", file=sys.stderr)
        return 2
    return asyncio.run(run(ask.parse_args(), key))


if __name__ == "__main__":
    sys.exit(main())
