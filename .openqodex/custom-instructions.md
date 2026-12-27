# Instructions for the OpenQodex reviewer

## What this repo is

A course assignment: a training exercise for emergency planners, with an AI agent, its own MCP server and a Prefab dashboard. It runs on one person's computer. `SPEC.md` is the approved design; section 12 lists the build steps. `mockup.html` is a sketch, not part of the app.

## Conventions the code follows

- The shortest code that meets the spec. Nothing is built for a later step.
- Crews, shelters and people to move are simulated on purpose (`planning.py`, `scenarios/`). `recorded/` holds raw answers of the sources.
- Refusals are `ToolError`s that say what happened, whether anything changed, and what to do next.

## Never flag

- Missing support for several users, accounts or deployment on the internet.
- Features that the spec leaves for a later step.

## Always check

- Every tool call, by either route, passes the guard in `desk_server.py`, and no tool exists without a rule.
- No access token or API key reaches a log, an error, the browser or a commit.
- Nothing from after the incident's clock is returned.
- A failed or refused change leaves the incident file as it was.
