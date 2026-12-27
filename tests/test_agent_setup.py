from pathlib import Path

import pytest
from typer.testing import CliRunner

from loregraph.cli import app


@pytest.mark.parametrize(
    ("agent", "rules", "base"),
    [
        ("codex", ".codex/AGENTS.md", ".agents"),
        ("claude", ".claude/CLAUDE.md", ".claude"),
        ("opencode", ".config/opencode/AGENTS.md", ".agents"),
    ],
)
def test_setup_agent(tmp_path: Path, monkeypatch, agent, rules, base):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / rules
    path.parent.mkdir(parents=True)
    path.write_text("# Personal")
    skill = tmp_path / base / "skills/loregraph/SKILL.md"
    runner = CliRunner()
    args = ["setup-agent", agent]
    assert runner.invoke(app, [*args, "--dry-run"]).exit_code == 0
    assert not skill.exists() and path.read_text() == "# Personal"
    for _ in range(2):
        assert runner.invoke(app, args).exit_code == 0
    assert path.read_text().startswith("# Personal\n\n## LoreGraph")
    assert path.read_text().count("`recall`") == 1
    skill.write_text("custom")
    assert runner.invoke(app, args).exit_code != 0
    assert skill.read_text() == "custom"
    assert runner.invoke(app, [*args, "--replace-skill"]).exit_code == 0
    assert "recall" in skill.read_text()
