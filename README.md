# 🌙 Night Shift — your agent works while you sleep

Built for Fly.io Hack-mas 2026 (Dec 26 – Jan 1). Drop tasks before bed;
a personal agent living in a Fly Sprite runs them overnight and delivers a
morning report with evidence. Anything that would send or publish stops at
an approval gate — nothing leaves without your click.

## Why Sprites connectors

Outside services are called through the Sprites connector gateway, so API
keys never enter the Sprite. Code the agent runs — or a prompt that tricks
it — cannot read or leak a key. Read/draft by default, approve before
outbound: the safety story is the architecture, not a promise.

This Hack-mas build runs live on the **GitHub connector** (verified with a
real gateway call from the Sprite). Tavily search and Box archiving are
implemented behind the same gateway interface and switch on when those
connectors are granted — no code change, executors detect the connection
IDs automatically.

## Run it

    python3 app.py            # offline demo loop (mock executors, labelled)
    python3 app.py --serve    # web UI on :8080 (task inbox + report + approve)

Inside a Sprite, connect GitHub in the dashboard, grant this Sprite
access, then set `GITHUB_CONNECTION_ID` from `sprite-env connectors list`.
Optional: `TAVILY_CONNECTION_ID`, `BOX_CONNECTION_ID` enable the research
and archive task kinds the same way.

## Task kinds

- `github` — open-issue check for a repo (live via connector)
- `research` — Tavily search with sources (needs Tavily connector)
- `draft` — writing drafts, always approval-gated
- `archive` — morning report archived to Box (needs Box connector)

Stdlib only. SQLite queue. One file.
