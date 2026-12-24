import subprocess
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[1] / "install.sh"


def install(*args):
    return subprocess.run([str(INSTALLER), *map(str, args)], capture_output=True, text=True)


def test_install_and_update_keep_research(tmp_path):
    (tmp_path / "research").mkdir()
    (tmp_path / "research" / "signals.jsonl").write_text("data", encoding="utf-8")
    assert install(tmp_path).returncode == 0
    skill = tmp_path / ".claude" / "skills" / "product-research"
    (skill / "stale.md").write_text("old", encoding="utf-8")
    assert install(tmp_path).returncode == 0
    assert (skill / "SKILL.md").exists() and not (skill / "stale.md").exists()
    assert (tmp_path / "research" / "signals.jsonl").read_text(encoding="utf-8") == "data"


def test_foreign_skill_with_same_name_is_untouched(tmp_path):
    skill = tmp_path / ".claude" / "skills" / "product-research"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: product-research\n---\n", encoding="utf-8")
    (skill / "notes.md").write_text("mine", encoding="utf-8")
    assert install(tmp_path).returncode == 1
    assert (skill / "notes.md").read_text(encoding="utf-8") == "mine"


def test_codex_target_and_bad_arguments(tmp_path):
    assert install(tmp_path, "codex").returncode == 0
    assert (tmp_path / ".agents" / "skills" / "product-research" / "SKILL.md").exists()
    assert install().returncode == 2 and install(tmp_path / "none").returncode == 2
