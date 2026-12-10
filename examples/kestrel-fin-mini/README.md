# Kestrel Fin mini pack

Synthetic export files from a fictional company, Kestrel Fin (`kestrel-fin.example`), for
trying Soldado end to end. Every name, address, id and key in it is made up. Keys appear by id
and last four characters only.

| Source | Files | What it holds |
|---|---|---|
| Entra | 14 | 19 users, groups, roles, applications and service principals, owners, consents, sign-ins |
| Okta | 5 | users, groups, apps and assignments, a system log |
| OpenAI | 8 | org users, projects, project members, service accounts, API keys, daily and hourly usage, audit log |
| Anthropic | 5 | users, workspaces and members, API keys, daily usage |
| GitHub | 4 | org members and their verified emails, Copilot seats, audit log |
| Microsoft 365 Copilot | 2 | Copilot seats, Copilot interaction audit records (metadata only) |

`interactions.jsonl` is a separate AI interaction log: 151 events from 25 sessions in which
people use AI agents, with short synthetic prompts. It feeds the activity graph.

## Run it

```bash
soldado init kf --from examples/kestrel-fin-mini/sources.example.yaml --non-interactive
soldado ingest kf/sources.yaml --out work/
soldado build work/events.v02.jsonl --config kf/config --out out/
soldado view out/
```

`ingest` reads 570 events (419 from the six sources' files, 151 from the interaction log) as
of 2026-12-08. `build` writes the activity graph (`out/internal/graph.html`) and the asserted
estate (`out/internal/estate.json`, 114 nodes); `view` writes `out/internal/view.html`.
