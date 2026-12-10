# Contributing

Thank you for helping. Bug reports, documentation fixes, new open adapters and tests are all
welcome. Please read the [code of conduct](CODE_OF_CONDUCT.md) first.

## Before you start

- For anything bigger than a small fix, open an issue first so we can agree on the approach.
- Use synthetic data only, in code, tests, issues and pull requests: `.example` domains, made-up
  names, placeholder keys. Never paste real exports, real tokens or real people's details.
- Security problems go through private reporting, not issues: see [SECURITY.md](SECURITY.md).

## Development setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check .
```

Both must pass before a pull request is merged. CI runs them on Python 3.10 to 3.14.

## What a good change looks like

- **Adapters** are a mapping file (`src/soldado/adapters/<source>/mapping.yaml`) plus tests on
  a small synthetic fixture. They read export files only, never call an API, and map metadata
  only: no prompt, response or message text. Record each field and its vendor documentation
  in `docs/source-schemas.md`, then run `python tools/gen_data_manifest.py`.
- **The vocabulary** (`src/soldado/vocabulary`) is documented by `docs/vocabulary.md`; run
  `python tools/gen_vocabulary_doc.py` after changing it.
- **Behaviour changes** come with a test and a line in `CHANGELOG.md`.
- Keep runtime dependencies to the four in `pyproject.toml`; propose a new one in an issue.

## Sign your work (DCO)

This project uses the [Developer Certificate of Origin 1.1](https://developercertificate.org/).
By adding a `Signed-off-by` line to a commit, you certify that you wrote the change or
otherwise have the right to submit it under the project's licence (Apache 2.0), as that
certificate sets out.

```bash
git commit -s -m "Explain the change"
```

This adds `Signed-off-by: Your Name <your.email@example.com>` using your git name and email.
Every commit in a pull request needs it; a check enforces this. To sign off commits you have
already made: `git rebase --signoff main`.

Contributions are accepted under the Apache License 2.0 (see [LICENSE](LICENSE)); there is no
separate contributor licence agreement.
