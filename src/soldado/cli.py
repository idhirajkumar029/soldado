"""Command line: init, ingest, validate, build, view, prune (plus plug-in commands)."""

from __future__ import annotations

import sys
from pathlib import Path

import click

from soldado import __version__
from soldado.config import ConfigError
from soldado.engine import INTERNAL_DIR, SHARE_DIR, Engine
from soldado.layers.raw import read_raw
from soldado.plugins import active

DEMO_HELP = "Demo data only: allow the published demo salt (same as SOLDADO_DEMO=1)."
PRO_ONLY = "This command needs Soldado Pro."
# Commands the open package names but leaves to a plug-in.
PLACEHOLDERS = ("report", "render", "slice")


def engine_for(config: str, demo: bool) -> Engine:
    try:
        # Without --demo, None lets SOLDADO_DEMO=1 decide.
        return Engine.from_config(config, demo=True if demo else None)
    except Exception as exc:  # config errors are user errors: show them plainly
        raise click.ClickException(str(exc)) from exc


class SoldadoGroup(click.Group):
    """The `soldado` group: the open commands, with plug-in commands added (a plug-in command
    replaces the placeholder of the same name)."""

    def _plugin_commands(self) -> dict[str, click.Command]:
        return {c.name: c for c in active().commands if c.name}

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        return self._plugin_commands().get(cmd_name) or super().get_command(ctx, cmd_name)

    def list_commands(self, ctx: click.Context) -> list[str]:
        return sorted(set(super().list_commands(ctx)) | set(self._plugin_commands()))


def version_lines() -> list[str]:
    """`soldado --version`: this package, then each loaded plug-in with its version."""
    registry = active()
    lines = [f"soldado, version {__version__}"]
    if not registry.plugins:
        return [*lines, "no plug-ins"]
    return [*lines, *(f"plug-in {name}, version {registry.versions.get(name, 'unknown')}"
                      for name in registry.plugins)]


def _show_version(ctx: click.Context, param: click.Parameter, value: bool) -> None:
    if not value or ctx.resilient_parsing:
        return
    for line in version_lines():
        click.echo(line)
    ctx.exit()


@click.group(cls=SoldadoGroup)
@click.option("--version", is_flag=True, expose_value=False, is_eager=True,
              callback=_show_version, help="Show the version and loaded plug-ins, then exit.")
def main() -> None:
    """Soldado: structure AI activity logs into a provenance-tracked graph."""


def _placeholder(name: str) -> click.Command:
    @click.command(name=name, help=PRO_ONLY, context_settings={
        "ignore_unknown_options": True, "allow_extra_args": True, "help_option_names": []})
    @click.pass_context
    def command(ctx: click.Context) -> None:
        click.echo(PRO_ONLY)
        ctx.exit(1)

    return command


for _name in PLACEHOLDERS:
    main.add_command(_placeholder(_name))


@main.command()
@click.argument("events", type=click.Path(exists=True, dir_okay=False))
def validate(events: str) -> None:
    """Check EVENTS (JSON lines) against the event contract."""
    layer = read_raw(events)
    click.echo(f"valid: {len(layer.events)}")
    click.echo(f"rejected: {len(layer.rejects)}")
    for reject in layer.rejects:
        click.echo(f"  line {reject.line_no}: {reject.reason}")
    if layer.rejects:
        sys.exit(1)


@main.command()
@click.argument("events", type=click.Path(exists=True, dir_okay=False))
@click.option("--config", "config", default="config", show_default=True,
              type=click.Path(file_okay=False), help="Folder with aliases/policy/slices YAML.")
@click.option("--out", "out", default="out", show_default=True, type=click.Path(file_okay=False))
@click.option("--demo", is_flag=True, help=DEMO_HELP)
def build(events: str, config: str, out: str, demo: bool) -> None:
    """Build every output from EVENTS: raw, triples, graph, estate (and plug-in outputs)."""
    try:
        result = engine_for(config, demo).build(events)
        written = result.write_all(out)
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    s = result.summary()
    click.echo(f"events read: {s['events_read']}  valid: {s['valid']}  rejected: {s['rejected']}")
    click.echo(f"nodes: {s['nodes']}  edges: {s['edges']}  sessions: {s['sessions']}")
    contributors = active().summary_contributors
    if not contributors:
        click.echo(f"estate: {s['estate_nodes']} nodes")
    for contributor in contributors:
        for text, to_stderr in (contributor.lines(s) if contributor.lines else []):
            click.echo(text, err=to_stderr)
    click.echo(f"extractor: {s['extractor']}")
    base = Path(out)
    for folder, note in ((INTERNAL_DIR, "contains real identities, do not share"),
                         (SHARE_DIR, "review before sharing")):
        paths = [p.relative_to(base) for p in written]
        paths = [rel for rel in paths if rel.parts[0] == folder]
        if not paths:
            continue
        click.echo(f"{base.name}/{folder}/  ({note})")
        for rel in paths:
            click.echo(f"  {Path(*rel.parts[1:])}")


@main.command()
@click.argument("folder", default=".", type=click.Path(file_okay=False))
@click.option("--from", "start", type=click.Path(exists=True, dir_okay=False),
              help="Start from an existing sources file, e.g. sources.example.yaml.")
@click.option("--non-interactive", is_flag=True,
              help="Ask nothing: take every answer from --from.")
@click.option("--force", is_flag=True, help="Overwrite an existing sources.yaml.")
def init(folder: str, start: str | None, non_interactive: bool, force: bool) -> None:
    """Write FOLDER/sources.yaml and a starter FOLDER/config/.

    Asks for the export folder of each source (or `skip`) and checks which documented export
    files it holds. Existing config files are kept."""
    from soldado.adapters import ADAPTERS, SourcesError
    from soldado.initialise import (
        LABELS,
        SKIP,
        check_folder,
        read_start,
        sources_text,
        write_config,
    )

    target = Path(folder)
    sources_file = target / "sources.yaml"
    if sources_file.exists() and not force:
        raise click.ClickException(f"{sources_file} exists; pass --force to overwrite it")
    if non_interactive and not start:
        raise click.ClickException("--non-interactive needs --from <sources file>")
    try:
        sources, interactions, as_of = read_start(start) if start else ({}, None, None)
    except SourcesError as exc:
        raise click.ClickException(str(exc)) from exc
    if not non_interactive:
        click.echo("For each source, give the folder of its export files, or `skip`.")
        for name in ADAPTERS:
            default = str(sources[name]) if sources.get(name) else SKIP
            while True:
                answer = click.prompt(f"{LABELS[name]}", default=default).strip()
                if answer in ("", SKIP):
                    sources[name] = None
                    break
                path = Path(answer).expanduser().resolve()
                if path.is_dir():
                    sources[name] = path
                    click.echo("  " + check_folder(name, path).describe())
                    break
                click.echo(f"  not a folder: {path}")
        log = click.prompt("AI interaction log (JSONL, optional)",
                           default=str(interactions) if interactions else SKIP).strip()
        interactions = None if log in ("", SKIP) else Path(log).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    sources_file.write_text(sources_text(target, sources, interactions, as_of),
                            encoding="utf-8")
    written = write_config(target / "config")
    click.echo(f"written: {sources_file}")
    for path in written:
        click.echo(f"written: {path}")
    for name in ADAPTERS:
        if sources.get(name):
            click.echo("  " + check_folder(name, sources[name]).describe())
    click.echo("next:")
    click.echo(f"  soldado ingest {sources_file} --out work/")
    click.echo(f"  soldado build work/events.v02.jsonl --config {target / 'config'} --out out/")


@main.command()
@click.argument("sources", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out", required=True, type=click.Path(file_okay=False),
              help="Folder for events.v02.jsonl, ingest_rejects.jsonl, ingest_summary.json.")
def ingest(sources: str, out: str) -> None:
    """Run the source adapters named in SOURCES (sources.yaml) over their export folders.

    Read-only: adapters read export files from disk and never call an API."""
    from soldado.adapters import EVENTS_FILE, SourcesError
    from soldado.adapters import ingest as run_ingest

    try:
        result = run_ingest(sources, out)
    except SourcesError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"as of: {result.as_of}")
    for src in result.sources:
        click.echo(f"  {src['source']}: {src['valid']} events, {src['rejected']} rejected, "
                   f"{src['ignored']} ignored ({len(src['files_read'])} files"
                   + (f"; missing {', '.join(src['files_missing'])}"
                      if src["files_missing"] else "")
                   + (f"; not mapped {', '.join(src['files_not_mapped'])}"
                      if src["files_not_mapped"] else "") + ")")
    for name, note in result.skipped.items():
        click.echo(f"  {name}: skipped, {note}")
    if result.interactions:
        click.echo(f"  interactions: {result.interactions} events copied through")
    click.echo(f"events: {len(result.events)}  rejected: {len(result.rejects)}")
    click.echo(f"written: {Path(out) / EVENTS_FILE}")


@main.command()
@click.argument("out", type=click.Path(exists=True, file_okay=False))
def view(out: str) -> None:
    """Write OUT/internal/view.html: the whole build on one offline page (real names)."""
    from soldado.outputs import BuildOutputs, OutputsError
    from soldado.view import write_view

    try:
        path = write_view(BuildOutputs.load(out))
    except OutputsError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"written: {path}  (internal: contains real names, do not share)")


@main.command()
@click.argument("out", type=click.Path(exists=True, file_okay=False))
@click.option("--config", "config", default="config", show_default=True,
              type=click.Path(file_okay=False), help="Config with slices.yaml retention_days.")
@click.option("--dry-run", is_flag=True, help="List what would be removed; remove nothing.")
def prune(out: str, config: str, dry_run: bool) -> None:
    """Remove files in OUT/internal/ older than slices.yaml `retention_days`."""
    from soldado.config import retention_days
    from soldado.retention import prune as prune_outputs

    try:
        days = retention_days(config)
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if days is None:
        click.echo("retention_days is not set in slices.yaml: nothing removed")
        return
    removed = prune_outputs(out, days, dry_run=dry_run)
    verb = "would remove" if dry_run else "removed"
    for path in removed:
        click.echo(f"  {verb}: {path}")
    click.echo(f"{verb} {len(removed)} file(s) older than {days} days from "
               f"{Path(out) / 'internal'}")


if __name__ == "__main__":
    main()
