"""
@c3:component
name: Scan Command
container: SeeForce CLI
description: |
  - Runs `seeforce scan` over the repo
  - Writes .seeforce/workspace.json
  - Prints advisory warnings: orphans, empty containers, unclaimed directories, round trips, unreadable descriptions
  - On --check-imports, reports component pairs the code imports across and no annotation declares
  - Exits non-zero on a parse error or an unresolved reference
short_desc: Scans the repo for annotations and writes .seeforce/workspace.json
uses:
- Annotation Scanner:
  - "parses the annotation blocks out of the repo's source files"
  - "counts the lines of code of each source file"
  short_desc: "parses annotations, counts lines"
- Workspace Builder:
  - "resolves the references between parsed elements"
  - "assembles the workspace"
  short_desc: "resolves and assembles the workspace"
- Static Facts Extractor: "reads the real imports"
- Ownership Inference: "says which component owns an imported file"
  short_desc: "owns an imported file"
"""
import json
import sys
from pathlib import Path

import c4parser
import click
from c4parser.exceptions import C4ParseError, C4ValidationError


@click.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--dry-run", is_flag=True, help="Print workspace JSON without writing file.")
@click.option("--output", "-o", default=None, help="Output file path (default: <path>/.seeforce/workspace.json).")
@click.option(
    "--check-imports", is_flag=True,
    help="Also report component pairs the code imports across that no annotation declares (slower).",
)
@click.option(
    "--ext", "-e", "extra_extensions", multiple=True,
    help=f"Additional file extension to scan, e.g. -e .mjs (defaults: {', '.join(sorted(c4parser.DEFAULT_EXTENSIONS))}).",
)
def scan(path: str, dry_run: bool, check_imports: bool, output: str | None, extra_extensions: tuple[str, ...]):
    """Scan PATH for C4 annotations and validate the workspace."""
    root = Path(path).resolve()

    extensions = None
    if extra_extensions:
        normalized = {e if e.startswith(".") else f".{e}" for e in extra_extensions}
        extensions = list(c4parser.DEFAULT_EXTENSIONS | normalized)

    click.echo(f"Scanning {root}...")
    try:
        elements = c4parser.scan(str(root), extensions=extensions)
    except C4ParseError as exc:
        raise click.ClickException(str(exc))

    if not elements:
        click.echo("No C4 annotations found.")
        return

    line_counts = c4parser.count_lines(str(root), extensions=extensions)
    try:
        workspace = c4parser.build(elements)
    except C4ValidationError as exc:
        click.echo(f"Validation error: {exc}", err=True)
        sys.exit(1)

    systems = workspace["model"]["softwareSystems"]
    n_containers = sum(len(s.get("containers", [])) for s in systems)
    n_components = sum(
        len(c.get("components", []))
        for s in systems
        for c in s.get("containers", [])
    )
    n_people = len(workspace["model"].get("people", []))
    people_note = f", {n_people} person(s)" if n_people else ""
    n_lexicon = len(workspace.get("lexicon", []))
    lexicon_note = f", {n_lexicon} lexicon entr{'y' if n_lexicon == 1 else 'ies'}" if n_lexicon else ""
    click.echo(
        f"Found {len(elements)} elements — "
        f"{len(systems)} system(s), {n_containers} container(s), "
        f"{n_components} component(s){people_note}{lexicon_note}"
    )

    for warning in c4parser.find_orphans(workspace):
        click.echo(f"Warning: {warning}", err=True)
    for warning in c4parser.find_empty_containers(workspace):
        click.echo(f"Warning: {warning}", err=True)
    containers = [e for e in elements if isinstance(e, c4parser.C4Container)]
    components = [e for e in elements if isinstance(e, c4parser.C4Component)]
    for warning in c4parser.find_unclaimed_directories(containers, components, line_counts):
        click.echo(f"Warning: {warning}", err=True)
    for warning in c4parser.find_round_trips(containers, components):
        click.echo(f"Warning: {warning}", err=True)
    for warning in c4parser.find_long_short_descriptions(workspace):
        click.echo(f"Warning: {warning}", err=True)
    for warning in c4parser.find_unreadable_descriptions(workspace):
        click.echo(f"Warning: {warning}", err=True)
    if check_imports:
        from seeforce_cli.mcp_ownership import infer_owner
        from seeforce_cli.mcp_static_facts import undeclared_edges
        for warning in undeclared_edges(str(root), workspace, infer_owner):
            click.echo(f"Undeclared: {warning}", err=True)
    click.echo(f"Workspace: {workspace['name']}")

    if dry_run:
        click.echo(json.dumps(workspace, indent=2))
        return

    out_path = Path(output) if output else root / ".seeforce" / "workspace.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(c4parser.export_workspace(workspace), encoding="utf-8")
    click.echo(f"Written: {out_path}")

    # NOTE: weights live beside the workspace and out of git, so a one-line edit never conflicts across pull requests.
    weights = {k: round(v) for k, v in c4parser.weigh_workspace(workspace, line_counts).items()}
    loc_path = out_path.parent / "loc.json"
    loc_path.write_text(json.dumps(weights, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    click.echo(f"Written: {loc_path}")
