import json
from unittest.mock import patch

from click.testing import CliRunner
from seeforce_cli.main import cli


def _config(tmp_path, api_url="https://example.com", token="tok123"):
    return {"api_url": api_url, "token": token}


def test_mcp_install_writes_claude_json(tmp_path):
    claude_json = tmp_path / ".claude.json"
    with patch("seeforce_cli.commands.mcp.load_config", return_value=_config(tmp_path)), \
         patch("seeforce_cli.commands.mcp._claude_json_path", return_value=claude_json):
        runner = CliRunner()
        result = runner.invoke(cli, ["mcp", "install", "--project-path", str(tmp_path), "--skip-project-id"])
    assert result.exit_code == 0, result.output
    data = json.loads(claude_json.read_text())
    assert "seeforce" in data["mcpServers"]
    entry = data["mcpServers"]["seeforce"]
    assert entry["type"] == "stdio"
    assert entry["env"]["SEEFORCE_API_TOKEN"] == "tok123"


def test_mcp_install_fails_without_token(tmp_path):
    claude_json = tmp_path / ".claude.json"
    with patch("seeforce_cli.commands.mcp.load_config", return_value={"api_url": "https://x.com", "token": None}), \
         patch("seeforce_cli.commands.mcp._claude_json_path", return_value=claude_json):
        runner = CliRunner()
        result = runner.invoke(cli, ["mcp", "install", "--project-path", str(tmp_path)])
    assert result.exit_code != 0
    assert "login" in result.output.lower()


def test_mcp_install_preserves_existing_mcp_entries(tmp_path):
    claude_json = tmp_path / ".claude.json"
    claude_json.write_text(json.dumps({"mcpServers": {"other-tool": {"type": "stdio"}}}))
    with patch("seeforce_cli.commands.mcp.load_config", return_value=_config(tmp_path)), \
         patch("seeforce_cli.commands.mcp._claude_json_path", return_value=claude_json):
        runner = CliRunner()
        runner.invoke(cli, ["mcp", "install", "--project-path", str(tmp_path), "--skip-project-id"])
    data = json.loads(claude_json.read_text())
    assert "other-tool" in data["mcpServers"]
    assert "seeforce" in data["mcpServers"]


def _run_install(tmp_path, extra_args=None):
    claude_json = tmp_path / ".claude.json"
    with patch("seeforce_cli.commands.mcp.load_config", return_value=_config(tmp_path)), \
         patch("seeforce_cli.commands.mcp._claude_json_path", return_value=claude_json):
        runner = CliRunner()
        args = ["mcp", "install", "--project-path", str(tmp_path), "--skip-project-id"]
        result = runner.invoke(cli, args + (extra_args or []))
    assert result.exit_code == 0, result.output
    return result


def test_mcp_install_writes_arch_sync_files(tmp_path):
    _run_install(tmp_path)
    hook = tmp_path / ".claude" / "hooks" / "arch-sync-check.sh"
    skill = tmp_path / ".claude" / "skills" / "seeforce-arch-check.md"
    settings = tmp_path / ".claude" / "settings.json"
    claude_md = tmp_path / "CLAUDE.md"
    assert hook.exists() and hook.stat().st_mode & 0o111  # executable
    assert skill.exists()
    assert "seeforce-arch-check" in skill.read_text()
    data = json.loads(settings.read_text())
    assert data["hooks"]["Stop"][0]["hooks"][0]["command"] == "bash .claude/hooks/arch-sync-check.sh"
    assert "<!-- seeforce:arch-sync-section -->" in claude_md.read_text()


def test_mcp_install_appends_to_existing_claude_md(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# My project rules\nDo the thing.\n")
    _run_install(tmp_path)
    content = (tmp_path / "CLAUDE.md").read_text()
    assert "My project rules" in content
    assert "Do the thing." in content
    assert "<!-- seeforce:arch-sync-section -->" in content


def test_mcp_install_preserves_existing_settings_hooks(tmp_path):
    settings_dir = tmp_path / ".claude"
    settings_dir.mkdir()
    (settings_dir / "settings.json").write_text(json.dumps({
        "hooks": {"PostToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "prettier --write"}]}]},
        "permissions": {"allow": ["Bash(npm *)"]},
    }))
    _run_install(tmp_path)
    data = json.loads((settings_dir / "settings.json").read_text())
    assert data["hooks"]["PostToolUse"][0]["hooks"][0]["command"] == "prettier --write"
    assert data["permissions"]["allow"] == ["Bash(npm *)"]
    assert data["hooks"]["Stop"][0]["hooks"][0]["command"] == "bash .claude/hooks/arch-sync-check.sh"


def test_mcp_install_is_idempotent(tmp_path):
    _run_install(tmp_path)
    claude_md_first = (tmp_path / "CLAUDE.md").read_text()
    settings_first = (tmp_path / ".claude" / "settings.json").read_text()
    _run_install(tmp_path)
    claude_md_second = (tmp_path / "CLAUDE.md").read_text()
    settings_second = (tmp_path / ".claude" / "settings.json").read_text()
    assert claude_md_first == claude_md_second
    assert settings_first == settings_second
    assert claude_md_second.count("<!-- seeforce:arch-sync-section -->") == 1
    assert json.loads(settings_second)["hooks"]["Stop"].__len__() == 1


def test_mcp_install_skip_claude_setup(tmp_path):
    _run_install(tmp_path, extra_args=["--skip-claude-setup"])
    assert not (tmp_path / ".claude" / "hooks" / "arch-sync-check.sh").exists()
    assert not (tmp_path / ".claude" / "skills" / "seeforce-arch-check.md").exists()
    assert not (tmp_path / "CLAUDE.md").exists()


def test_mcp_update_refreshes_token_in_place(tmp_path):
    # A re-login writes a new token to config.toml but leaves ~/.claude.json
    # holding the old one; update is what closes that gap.
    claude_json = tmp_path / ".claude.json"
    claude_json.write_text(json.dumps({
        "mcpServers": {
            "other-tool": {"type": "stdio"},
            "seeforce": {"type": "stdio", "command": "seeforce-mcp", "args": [],
                         "env": {"SEEFORCE_API_URL": "https://example.com",
                                 "SEEFORCE_API_TOKEN": "stale-token"}},
        }
    }))
    with patch("seeforce_cli.commands.mcp.load_config", return_value=_config(tmp_path, token="fresh-token")), \
         patch("seeforce_cli.commands.mcp._claude_json_path", return_value=claude_json):
        runner = CliRunner()
        result = runner.invoke(cli, ["mcp", "update", "--project-path", str(tmp_path)])
    assert result.exit_code == 0, result.output
    data = json.loads(claude_json.read_text())
    assert data["mcpServers"]["seeforce"]["env"]["SEEFORCE_API_TOKEN"] == "fresh-token"
    assert "other-tool" in data["mcpServers"]


def test_mcp_update_refuses_when_not_installed(tmp_path):
    claude_json = tmp_path / ".claude.json"
    claude_json.write_text(json.dumps({"mcpServers": {}}))
    with patch("seeforce_cli.commands.mcp.load_config", return_value=_config(tmp_path)), \
         patch("seeforce_cli.commands.mcp._claude_json_path", return_value=claude_json):
        runner = CliRunner()
        result = runner.invoke(cli, ["mcp", "update", "--project-path", str(tmp_path)])
    assert result.exit_code != 0
    assert "mcp install" in result.output


def _traceable(tmp_path, *, catalogue=True, workspace=True):
    seeforce = tmp_path / ".seeforce"
    seeforce.mkdir(exist_ok=True)
    if workspace:
        items = [{"id": "c-importer", "name": "Importer"}, {"id": "c-tokens", "name": "Tokens"}]
        items[0]["relationships"] = [{"destinationId": "c-tokens", "description": "asks for a token"}]
        (seeforce / "workspace.json").write_text(json.dumps({
            "model": {"softwareSystems": [
                {"id": "s", "name": "SeeForce", "containers": [
                    {"id": "cli", "name": "SeeForce CLI", "components": items}
                ]}
            ]}
        }))
    if catalogue:
        (seeforce / "features.json").write_text(json.dumps({
            "version": 1,
            "generated_at": "2026-12-15T00:00:00Z",
            "categories": [{"name": "Projects", "features": [{
                "id": "import-a-project",
                "name": "Import a project",
                "intent": "Turn a repo into a map.",
                "kind": "capability",
                "components": ["Importer (SeeForce CLI)", "Tokens (SeeForce CLI)"],
                "reviewed_at": None,
                "entry_points": ["cli:import"],
                "paths": [],
            }]}],
        }))
    return tmp_path


def _trace(tmp_path, feature_id="import-a-project"):
    import asyncio

    from seeforce_cli import mcp_server

    with patch.object(mcp_server, "resolve_project_root", return_value=tmp_path):
        return asyncio.run(mcp_server.trace_feature(feature_id))


def test_trace_feature_serves_the_guide_and_the_declared_relationships(tmp_path):
    out = _trace(_traceable(tmp_path))
    assert "Tracing a feature" in out
    assert '"id": "import-a-project"' in out
    assert "Importer (SeeForce CLI) → Tokens (SeeForce CLI): asks for a token" in out


def test_trace_feature_fails_diagnosably_on_an_unknown_id(tmp_path):
    out = _trace(_traceable(tmp_path), feature_id="ghost")
    assert "trace_feature failed" in out
    assert "import-a-project" in out


def test_trace_feature_fails_diagnosably_without_a_catalogue(tmp_path):
    out = _trace(_traceable(tmp_path, catalogue=False))
    assert "trace_feature failed" in out
    assert "catalogue_features" in out


def test_trace_feature_fails_diagnosably_without_a_workspace(tmp_path):
    out = _trace(_traceable(tmp_path, workspace=False))
    assert "trace_feature failed" in out
    assert "seeforce scan ." in out


def test_trace_feature_writes_nothing(tmp_path):
    root = _traceable(tmp_path)
    before = {p.name: p.read_bytes() for p in (root / ".seeforce").iterdir()}
    _trace(root)
    assert {p.name: p.read_bytes() for p in (root / ".seeforce").iterdir()} == before
