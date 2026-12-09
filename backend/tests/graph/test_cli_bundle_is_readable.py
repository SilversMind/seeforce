import json
import tempfile
from pathlib import Path

from apps.graph.bundle import read_bundle_from_zip
from click.testing import CliRunner
from django.test import SimpleTestCase
from seeforce_cli.main import cli

WORKSPACE = {"name": "Acme Shop", "model": {"people": [], "softwareSystems": []}}
CATALOGUE = {"version": 1, "categories": []}
PROJECT = {"project_id": "local:acme-shop"}


class CliBundleIsReadableTests(SimpleTestCase):
    """The one test that pins `seeforce bundle` to the reader the upload endpoint runs."""

    def test_the_reader_accepts_the_zip_the_cli_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            seeforce = Path(tmp) / ".seeforce"
            seeforce.mkdir()
            (seeforce / "workspace.json").write_text(json.dumps(WORKSPACE))
            (seeforce / "features.json").write_text(json.dumps(CATALOGUE))
            (seeforce / "project.json").write_text(json.dumps(PROJECT))
            result = CliRunner().invoke(cli, ["bundle", tmp])
            self.assertEqual(result.exit_code, 0, result.output)
            with open(Path(tmp) / ".seeforce.zip", "rb") as zf:
                files = read_bundle_from_zip(zf)
        self.assertEqual(files, {"workspace.json": WORKSPACE, "features.json": CATALOGUE, "project.json": PROJECT})
