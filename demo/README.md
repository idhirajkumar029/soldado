# Demo events

A small hand-written example of the interaction contract (version 0.1): two people, Priya and
Raj, ask the same finance copilot for a summary. Everything is fictional (`corp.example`,
`vend0r-pay.example`).

| File | What it is |
|---|---|
| `events.jsonl` | 13 valid events in two sessions, with messy handles (`Priya Sharma`, `RMEHTA`, `app-7f3a`) and mixed tool spellings (`SendEmail`, `fetch-url`) |
| `bad_events.jsonl` | 3 lines that break the contract, each for a different reason |
| `config/` | the aliases, policy and output settings these events need |

```bash
soldado validate demo/events.jsonl          # valid: 13
soldado validate demo/bad_events.jsonl      # rejected: 3, with line numbers and reasons
soldado build demo/events.jsonl --config demo/config --out out-demo/
```

What to look for in `out-demo/internal/graph.html`:

- Priya's session: a search on the company's SharePoint (a trusted source), then a summary.
- Raj's session: a page fetched from an outside host, a payroll file read (a sensitive
  resource), then an email to an outside address. Raj is a privileged identity.
- Every handle resolves to one identity and one agent through `config/aliases.yaml`.
- The retrieved page carries four invisible characters (`invisible_chars: 4` on its content
  node): text a person would not see.

For a whole estate (six platforms' exports, 19 people), use the mini pack: see the README's
quickstart.
