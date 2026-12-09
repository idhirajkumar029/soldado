# The event contract

Soldado's core reads one input shape: JSON lines, one event per line, each naming its
`contract_version`. `soldado ingest` turns vendor exports into these events; you can also
write them yourself (an AI interaction log, or another source). `soldado validate FILE` checks a
file against this page and lists every rejected line with its reasons. The rules live in
`src/soldado/contract.py`; this page describes them.

Supported versions: **0.1** and **0.2**. Version 0.2 accepts every 0.1 event unchanged.

## Every event

| Field | Required | Notes |
|---|---|---|
| `contract_version` | yes | `"0.1"` or `"0.2"` |
| `event_id` | yes | unique within the file (a repeat is rejected) |
| `ts` | yes | ISO-8601; a time without an offset is read as UTC |
| `type` | yes | one of the types below |
| `source_system` | yes | where the event came from (`entra`, `openai`, `ai-platform`, …) |

Value rules for any event that carries these fields:

- `args`, `extra`, `attrs`, `include`, `exclude` are objects.
- `scopes`, `categories`, `refs`, `controls` are lists.
- `requests`, `tokens_in`, `tokens_out` are whole numbers, 0 or more.
- `unknown` is a value, never a blank: write `"unknown"` rather than leaving a field empty.

## Version 0.1: AI interactions

Interaction events always belong to a session, so they also need `session` and `actor`.

| Type | Also required |
|---|---|
| `signin` | — (`risk_level`, if given: none, low, medium, high, hidden, unknownFutureValue) |
| `agent_session` | `agent` |
| `prompt` | `agent`, `content` |
| `retrieval` | `agent`, `content`, `source` |
| `tool_call` | `agent`, `tool` (arguments in `args`) |
| `response` | `agent`, `content` |

`content` text is read in memory to compute a hash, a length and `pii` / `secret` flags. It is
never stored, not even in `out/internal/` (see SECURITY.md). A `signin` with
`contract_version: "0.2"` needs `actor` but no `session` (an identity provider's sign-in log has
no AI session).

## Version 0.2: facts about the estate

These describe who owns, may do or used what. They need no `session`.

| Type | Also required | Enumerated values |
|---|---|---|
| `entity_snapshot` | `platform`, `entity_type`, `entity_id` | `entity_type`: person, account, group, role, application, service_principal, ai_project, service_account, credential, seat, resource, model, tool, policy |
| `grant` | `platform`, `grantee`, `grant_type`, `scopes` | `grant_type`: delegated, application |
| `ownership` | `platform`, `subject`, `owner`, `relation` | `relation`: owner, creator |
| `membership` | `platform`, `member`, `container`, `relation` | `relation`: member, role, eligible, project_member, workspace_member |
| `policy_snapshot` | `platform`, `policy_id`, `state` | `state`: enabled, disabled, report_only |
| `ai_usage` | `platform`, `credential`, `model`, and one of `requests`, `tokens_in`, `tokens_out` | |
| `data_access` | `platform`, `actor`, `resource`, `operation` | |

A plug-in can add fact types of its own and more values for an enumerated field
(`Registry.add_event_type`, `Registry.add_enum_values`; see [plugins.md](plugins.md)). With the
plug-in not installed, its events are rejected like any other unknown type.

Credentials are named by id and, where a vendor gives it, the last four characters of the key
(`attrs.key_last4`). A full key never belongs in an event.

## Examples

```json
{"contract_version": "0.1", "event_id": "e-3", "ts": "2026-12-01T09:00:05Z", "type": "prompt",
 "source_system": "ai-platform", "session": "s-1", "actor": "sample-user@corp.example",
 "agent": "finance-copilot", "content": "Summarise this vendor invoice"}

{"contract_version": "0.2", "event_id": "openai:usage:1", "ts": "2026-12-01T00:00:00Z",
 "type": "ai_usage", "source_system": "openai", "platform": "openai",
 "credential": "key_abc", "model": "gpt-x", "requests": 12, "tokens_in": 3400}
```

## Rejected lines

A line that is not JSON, breaks a rule above or repeats an `event_id` is rejected, never
dropped silently. `soldado validate` prints each with its line number and reasons;
`soldado build` writes them to `out/internal/raw/rejects.jsonl` (line number, reasons and a hash
of the line).

## Adding a version

A new version is added to `SUPPORTED_CONTRACT_VERSIONS`, with entries for any new types in
`REQUIRED_BY_TYPE` and `ENUMS`. Old versions stay accepted.
