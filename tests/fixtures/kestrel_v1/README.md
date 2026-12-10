# Kestrel Fin pack v1 (synthetic test data)

A small, hand-made pack for a fictional company, Kestrel Fin (`kestrel-fin.example`). Every
name, address and record in it is invented.

| Path | What it holds | Read by |
|---|---|---|
| `soldado_input/events.jsonl` | 151 contract v0.1 events in 25 sessions | `tests/public/test_answer_key_v1.py` |
| `soldado_input/config/` | Aliases, policy and output settings for those events | the same test |
| `sources/entra/`, `sources/openai/`, `sources/github/` | Exports that differ from the documented shapes | `tests/public/test_adapters.py` |

The source files were made by hand before the adapters existed, so they do not all match
[docs/source-schemas.md](../../../docs/source-schemas.md). The adapters must load what they can
and give a reason for every record they reject.

For a pack that does follow the documented shapes, see
[examples/kestrel-fin-mini](../../../examples/kestrel-fin-mini/).
