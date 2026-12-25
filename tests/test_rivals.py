import json

import pytest

import records
import report
import research
import rivals
from signals import SignalError, normalize_signal

ALPHA = {"name": "Alpha", "type": "direct", "insight": "Злятся из-за потери данных, Alpha считает это нормой"}
BETA = {"name": "Beta", "type": "adjacent"}


def data(signals=(), competitors=(ALPHA, BETA), kind="product"):
    return {"profile": {"segment": "a", "job": "b", "market": "c", "kind": kind, "competitors": list(competitors)},
            "signals": list(signals), "opportunities": [], "experiments": [],
            "coverage": [{"source": "x", "pass": "p", "status": "ok", "period_from": "2029-01-01", "period_to": "2030-01-01",
                          "found": 1, "checked_at": "2030-01-10"}] if signals else []}


@pytest.fixture
def voice(make_signal):
    def build(author, subject="Alpha", kind="complaint", themes=("потеря данных",), **changes):
        return normalize_signal(make_signal(native_id=author + subject + kind, author=author, subject=subject,
                                            signal_type=kind, themes=list(themes), **changes))

    return build


def row(result, name):
    return next(r for r in result["rivals"] if r["name"] == name)


def test_unhappy_customers_are_counted_once_per_person(voice):
    s = [voice("a"), voice("a", kind="churn"), voice("b"), voice("c", kind="praise"), voice("d", kind="feature_request")]
    alpha = row(rivals.summary(data(s)), "Alpha")
    assert (alpha["customers"], alpha["unhappy"], alpha["left"], alpha["happy"]) == (4, 2, 1, 1)
    assert alpha["themes"][0]["theme"] == "потеря данных" and alpha["themes"][0]["customers"] == 2


def test_vendor_words_are_not_discontent(voice):
    s = [voice("a", evidence_class="vendor_case", buyer="Firm"), voice("b", evidence_class="commentary")]
    assert row(rivals.summary(data(s)), "Alpha")["unhappy"] == 0


def test_name_is_matched_without_case_and_by_alias(voice):
    s = [voice("a", subject="alpha "), voice("b", subject="Alpha Pro")]
    result = rivals.summary(data(s, [{**ALPHA, "aliases": ["alpha pro"]}]))
    assert row(result, "Alpha")["unhappy"] == 2 and result["unlisted"] == []


def test_same_pain_at_two_rivals_is_a_market_gap(voice):
    s = [voice("a"), voice("b", subject="Beta"), voice("c", subject="Beta", themes=("цена",))]
    assert [(g["theme"], g["rivals"]) for g in rivals.summary(data(s))["shared"]] == [("потеря данных", ["Alpha", "Beta"])]


def test_discontent_with_unlisted_product_is_not_lost(voice):
    assert rivals.summary(data([voice("a", subject="Gamma")]))["unlisted"] == ["Gamma"]


def test_causes_are_counted(voice):
    s = [voice("a", cause="choice"), voice("b", cause="choice"), voice("c", cause="bug")]
    assert row(rivals.summary(data(s)), "Alpha")["causes"] == {"choice": 2, "bug": 1}


def test_unknown_cause_is_refused(make_signal):
    with pytest.raises(SignalError, match="cause"):
        normalize_signal(make_signal(cause="зло"))


def test_check_requires_a_direct_rival():
    assert any("прям" in p for p in records.problems(data(competitors=[BETA])))
    assert any("прям" in p for p in records.problems(data(competitors=[])))


def test_check_requires_discontent_of_direct_rival_or_an_explanation(voice):
    s = [voice("a", kind="praise")]
    assert any("Alpha" in p and "complaints_note" in p for p in records.problems(data(s)))
    explained = {**ALPHA, "complaints_note": "Прочитал 40 отзывов, жалоб нет"}
    assert records.problems(data(s, [explained])) == []


def test_check_requires_a_conclusion_about_direct_rival(voice):
    silent = {"name": "Alpha", "type": "direct"}
    assert any("Alpha" in p and "insight" in p for p in records.problems(data([voice("a")], [silent])))
    assert records.problems(data([voice("a")])) == []


def test_market_research_needs_no_rivals():
    assert records.problems(data(competitors=[], kind="market")) == []


@pytest.mark.parametrize("bad", ["Alpha", [1], [{"name": "", "type": "direct"}], [{"name": "A", "type": "враг"}],
                                 [{"name": "A", "type": "direct", "aliases": "x"}], [ALPHA, {**ALPHA, "name": "alpha"}]])
def test_bad_rival_list_is_explained_not_crashed(bad):
    broken = {**data(), "profile": {**data()["profile"], "competitors": bad}}
    assert any("profile.competitors" in p for p in records.problems(broken))
    assert "Исследование" in report.render(broken, "2030-01-10")


def test_report_has_rivals_section_with_both_sides(voice):
    s = [voice("a", summary="Пропал час записи"), voice("b", subject="Beta", summary="И тут пропало"),
         voice("c", kind="praise", summary="Быстро ставится")]
    html = report.render(data(s), "2030-01-10")
    start = html.index("Чем недовольны клиенты конкурентов")
    assert start < html.index("Общая боль рынка") < html.index("Насколько этому верить")
    for text in ("Злятся из-за потери данных", "Пропал час записи", "За что хвалят", "Быстро ставится"):
        assert html.index(text) > start


def test_report_without_rivals_has_no_empty_section():
    assert "Чем недовольны клиенты" not in report.render(data(competitors=[]), "2030-01-10")


def test_rivals_command(tmp_path, capsys, make_signal):
    root, batch = tmp_path / "r", tmp_path / "b.jsonl"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    assert profile["competitors"] == []
    (root / "profile.json").write_text(json.dumps({**profile, "competitors": [ALPHA]}), encoding="utf-8")
    batch.write_text(json.dumps(make_signal(subject="Alpha", themes=["экспорт"])), encoding="utf-8")
    research.main(["--root", str(root), "add", "signals", str(batch)])
    capsys.readouterr()
    assert research.main(["--root", str(root), "rivals"]) == 0
    assert json.loads(capsys.readouterr().out)["rivals"][0]["unhappy"] == 1


def test_old_signal_without_type_does_not_crash(voice):
    old = {k: v for k, v in voice("a").items() if k != "signal_type"}
    assert row(rivals.summary(data([old])), "Alpha")["unhappy"] == 0
    assert "Исследование" in report.render(data([old]), "2030-01-10")


def test_empty_base_does_not_pass_as_studied_rival():
    assert any("Alpha" in p and "complaints_note" in p for p in records.problems(data()))


@pytest.mark.parametrize("bad", [[{"name": "A", "type": ["direct"]}], [{"name": "A", "type": "direct", "aliases": [""]}],
                                 [{"name": "A", "type": "direct", "aliases": [None]}],
                                 [ALPHA, {"name": "B", "type": "adjacent", "aliases": ["alpha"]}]])
def test_ambiguous_rivals_are_refused(bad):
    assert any("profile.competitors" in p for p in records.problems(data(competitors=bad)))


def test_note_about_missing_complaints_is_shown():
    html = report.render(data(competitors=[{"name": "Alpha", "type": "direct", "complaints_note": "Прочитано 40"}]), "2030-01-10")
    assert "Прочитано 40" in html


@pytest.mark.parametrize("command", [["rivals"], ["report", "--date", "2030-01-10"]])
def test_bad_rival_list_stops_commands_with_reason(tmp_path, capsys, command):
    root = tmp_path / "r"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    (root / "profile.json").write_text(json.dumps({**profile, "competitors": [{**ALPHA, "type": "Direct"}]}), encoding="utf-8")
    capsys.readouterr()
    assert research.main(["--root", str(root), *command]) == 2
    assert "profile.competitors[1].type" in capsys.readouterr().err
