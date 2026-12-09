# Security

Soldado is an alpha. It is not a security product and has had no external review. This page
says what it protects, what it does not, and how to report a problem.

## What is worth protecting

Soldado builds a map of **who and what can reach AI, and what it did with it**: which accounts
hold which AI keys, seats and grants, which person used which agent, which tools it called,
what it read and where data went. For an attacker that map is a shortlist of privileged
accounts, live keys and open egress paths. Treat every output as sensitive as the exports it
came from, and usually more so, because it is already joined up.

## Where data goes

| Path | Contents | Who may see it |
|---|---|---|
| `work/` (`soldado ingest`) | `events.v02.jsonl`, the events the build reads. Real account names and emails. | Analysts only. Delete it after a build. |
| `out/internal/` (`soldado build`, `soldado view`) | The raw copy, triples, `graph.json`, `graph.html`, `estate.json`, `view.html`. Real identities, session ids, full email addresses. | Analysts only. Never share, attach or commit it. |

Soldado separates these folders by name. It does not encrypt them or control who reads them.
Plug-ins may write more; the open package writes nothing to `out/share/`.

## Content and URLs

Everywhere under `out/`:

- Prompt, response and retrieved text is never stored. Each text is kept as its SHA-256 hash,
  its length and two flags (`pii`, `secret`). The copy of the input in
  `out/internal/raw/events.valid.jsonl` holds those facts in place of the text, and
  `raw/rejects.jsonl` holds a rejected line's number, reasons and hash, not the line.
- A short masked preview of each text is opt-in: `content: {preview: true}` in
  `config/slices.yaml`. It replaces emails, phone numbers, secrets, long numbers and URLs,
  strips invisible characters, and stays in `out/internal/`. It is off by default.
- URLs keep their scheme, host, path and parameter names. Query values and `key=value`
  fragment values are masked to their last four characters (`token=****3456`); values of
  eight characters or fewer are masked whole; a password in a URL becomes `****`.

In `work/`:

- The six open adapters (Entra, Okta, OpenAI, Anthropic, GitHub, Microsoft 365 Copilot) read
  metadata only: no adapter maps a prompt, response or message field, so the events they add
  to `work/events.v02.jsonl` hold no content text. A test checks every open mapping for this,
  and [docs/data-manifest.md](docs/data-manifest.md) lists every field each adapter reads.
- The one exception is your own AI interaction log (`interactions:` in `sources.yaml`), if
  you give one: `soldado ingest` copies its lines into `work/events.v02.jsonl` unchanged,
  because the build needs the text to hash it.

## Credentials

No secret value enters Soldado. Adapters keep key ids and, where the vendor gives it, the last
four characters of a key: Entra `passwordCredentials` keep `keyId`, dates and display name
(the `hint` is dropped); OpenAI and Anthropic keys keep their id and the last four of the
redacted value.

## Read-only design

Soldado reads files and writes files. Adapters read export files from disk. Soldado makes no
network calls, sends no telemetry, does not connect to identity providers or AI platforms, and
takes no action on what it finds. `graph.html` and `view.html` are self-contained: they load
nothing from the internet. Config is parsed with `yaml.safe_load`. The main risks are
therefore:

- output files left where the wrong people can read them;
- malformed or hostile input (very large files, crafted text). Input is validated against the
  event contract, but there are no size limits yet;
- dependencies. Exact versions are in `requirements-lock.txt`. `tools/sbom.sh` builds a
  CycloneDX SBOM (`sbom.cdx.json`) from the runtime part of that file, using `cyclonedx-bom`,
  a development tool (`pip install -e ".[dev]"`) and never a runtime dependency.

## Retention

`retention_days` in `config/slices.yaml` sets how long files in `out/internal/` are kept.
`soldado prune <out>` removes older files (by modification time) and the empty folders left
behind; `--dry-run` lists them first. Nothing runs in the background: schedule `prune`
yourself. `work/` is not pruned.

## Supported versions

Only the latest release gets fixes while Soldado is an alpha.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private vulnerability
reporting on this repository (**Security → Report a vulnerability**). Include the version
(`soldado --version`), what you ran and what you saw, with synthetic data only. Expect an
acknowledgement within a few working days. There is no bug bounty.
