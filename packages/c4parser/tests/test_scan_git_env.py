"""A scan must resolve each file against its repository even when git's own environment is set."""
import subprocess

from c4parser.scanner import scan

COMPONENT = '"""\n@c3:component\nname: Alpha\ncontainer: C\ndescription: A component.\n"""\n'


def test_a_scan_run_from_a_git_hook_still_reports_the_path_from_the_repo_root(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "alpha.py").write_text(COMPONENT)

    # NOTE: git exports these to every hook, and they make `rev-parse --show-toplevel` answer with the cwd.
    monkeypatch.setenv("GIT_DIR", str(tmp_path / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / ".git" / "index"))

    assert [e.source_file for e in scan(str(tmp_path))] == ["pkg/alpha.py"]
