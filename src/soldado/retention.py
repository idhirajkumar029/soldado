"""`soldado prune`: remove internal outputs older than `retention_days`."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path


def prune(out_dir: str | Path, retention_days: int, now: datetime | None = None,
          dry_run: bool = False) -> list[Path]:
    """Remove files in <out>/internal/ last modified more than `retention_days` ago.
    Empty folders left behind are removed too. Returns the files removed (or that would be)."""
    internal = Path(out_dir) / "internal"
    if not internal.is_dir():
        return []
    cutoff = (now or datetime.now()).timestamp() - retention_days * 86400
    old = sorted(p for p in internal.rglob("*") if p.is_file() and p.stat().st_mtime < cutoff)
    if not dry_run:
        for p in old:
            p.unlink()
        for folder in sorted((d for d in internal.rglob("*") if d.is_dir()),
                             key=lambda d: len(d.parts), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
    return old
