import json
import zipfile
from pathlib import Path

from click.testing import CliRunner
from seeforce_cli.main import cli


def _repo(tmp_path: Path, **members) -> Path:
    seeforce = tmp_path / ".seeforce"
    seeforce.mkdir()
    for name, payload in members.items():
        (seeforce / f"{name}.json").write_text(json.dumps(payload))
    return tmp_path


def _names(zip_path: Path) -> list[str]:
    with zipfile.ZipFile(zip_path) as zf:
        return sorted(zf.namelist())


def test_packs_the_contract_members(tmp_path):
    root = _repo(tmp_path, workspace={"name": "T"}, features={"version": 1}, project={"project_id": "t"})
    result = CliRunner().invoke(cli, ["bundle", str(root)])
    assert result.exit_code == 0, result.output
    assert _names(root / ".seeforce.zip") == [
        ".seeforce/features.json",
        ".seeforce/project.json",
        ".seeforce/workspace.json",
    ]


def test_leaves_out_unknown_files(tmp_path):
    root = _repo(tmp_path, workspace={"name": "T"})
    (root / ".seeforce" / "notes.md").write_text("private")
    (root / ".seeforce" / ".DS_Store").write_bytes(b"\x00")
    result = CliRunner().invoke(cli, ["bundle", str(root)])
    assert result.exit_code == 0, result.output
    assert _names(root / ".seeforce.zip") == [".seeforce/workspace.json"]
    assert "No .seeforce/features.json" in result.output


def test_refuses_without_a_workspace(tmp_path):
    root = _repo(tmp_path, features={"version": 1})
    result = CliRunner().invoke(cli, ["bundle", str(root)])
    assert result.exit_code == 2
    assert "run `seeforce scan .` first" in result.output
    assert not (root / ".seeforce.zip").exists()


def test_output_option_picks_the_target(tmp_path):
    root = _repo(tmp_path, workspace={"name": "T"})
    target = tmp_path / "out" / "map.zip"
    result = CliRunner().invoke(cli, ["bundle", str(root), "-o", str(target)])
    assert result.exit_code == 0, result.output
    assert _names(target) == [".seeforce/workspace.json"]
