from pathlib import Path

import pytest

import records
import store

CASES = sorted(p.parent for p in (Path(__file__).resolve().parents[1] / "evals").glob("*/prompt.md"))


def test_cases_exist():
    assert len(CASES) >= 10


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_case_is_complete(case):
    prompt = (case / "prompt.md").read_text(encoding="utf-8")
    assert prompt.count("---") >= 2 and "Input files:" in prompt
    assert "name: %s\n" % case.name in (case / "case.yaml").read_text(encoding="utf-8")
    assert list((case / "graders").glob("*.md")) and list((case / "files").glob("**/sources/*.md"))
    for base in case.glob("files/**/profile.json"):
        assert records.damaged(store.load(base.parent)) == []


def test_base_with_hidden_errors_is_not_called_finished():
    base = next(c for c in CASES if c.name == "trusted-base") / "files" / "product" / "research" / "product-research"
    assert any("verify" in p for p in records.problems(store.load(base)))
