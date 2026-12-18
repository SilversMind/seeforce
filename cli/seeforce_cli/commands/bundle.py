"""
@c3:component
name: Bundle Command
container: SeeForce CLI
description: |
  - Runs `seeforce bundle` over a scanned repo
  - Writes the .seeforce.zip the upload screen expects, holding only workspace.json, features.json and project.json
  - Refuses without .seeforce/workspace.json, telling you to scan first
  - Reports which of the two optional files it left out, the feature catalogue included
short_desc: Packs .seeforce/ into the zip the upload screen expects
uses:
- Backend/Bundle Ingest: "writes the .seeforce.zip it reads: workspace.json, plus features.json and project.json when scanned"
  technology: zip
"""
import zipfile
from pathlib import Path

import click

# NOTE: the members and their optionality mirror BUNDLE in backend/apps/graph/bundle.py, which reads this zip.
MEMBERS = (("workspace.json", True), ("features.json", False), ("project.json", False), ("loc.json", False))
SEEFORCE = ".seeforce"


class BundleError(click.ClickException):
    """A usage failure; exit code 2, as the other commands' load failures use."""
    exit_code = 2


@click.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--output", "-o", default=None, help="Zip to write (default: <path>/.seeforce.zip).")
def bundle(path: str, output: str | None):
    """Pack PATH's .seeforce folder into the zip the SeeForce upload screen expects."""
    root = Path(path).resolve()
    present = [(name, root / SEEFORCE / name) for name, _ in MEMBERS if (root / SEEFORCE / name).is_file()]
    found = {name for name, _ in present}
    for name, required in MEMBERS:
        if required and name not in found:
            raise BundleError(f"{SEEFORCE}/{name} not found in {root} — run `seeforce scan .` first")
        if not required and name not in found:
            click.echo(f"No {SEEFORCE}/{name} — skipped, it is optional.")

    target = Path(output).resolve() if output else root / f"{SEEFORCE}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, source in present:
            zf.write(source, f"{SEEFORCE}/{name}")
    click.echo(f"Wrote {target} ({', '.join(name for name, _ in present)}).")
