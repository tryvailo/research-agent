import json

import pytest

import records
import report
import research
from scoring import evaluate, rank
from signals import normalize_signal

SEGMENTS = [{"key": "buyer", "name": "Покупатель", "job": "Купить"}, {"key": "shop", "name": "Магазин", "job": "Продать"}]
FIX = {"opportunity_id": "f1", "title": "Скрытая реклама", "problem": "Посетитель введён в заблуждение",
       "proof": "Код и открытая страница, 10.01.2030", "solution": "Поставить пометку", "decision": "Fix"}


def data(profile=None, signals=(), opportunities=()):
    return {"profile": {"segment": "a", "job": "b", "market": "c", **(profile or {})}, "signals": list(signals),
            "opportunities": list(opportunities), "experiments": [], "coverage": [{"source": "x"}] if signals else []}


@pytest.fixture
def voices(make_signal):
    def build(key, names, **changes):
        extra = {"segment_key": key} if key else {}
        return [normalize_signal(make_signal(native_id=n, author=n, **extra, **changes)) for n in names]

    return build


def test_fix_needs_proof_but_not_demand_or_scores():
    assert records.opportunity(FIX, data())["decision"] == "Fix"
    assert records.problems(data(opportunities=[FIX])) == []


@pytest.mark.parametrize("field", ["proof", "solution", "problem", "title"])
def test_fix_without_proof_is_refused(field):
    with pytest.raises(records.RecordError, match=field):
        records.opportunity({**FIX, field: " "}, data())


def test_fix_goes_first_and_has_no_score(make_opportunity):
    ranked = rank([make_opportunity(), FIX], [], [])
    assert ranked[0]["opportunity_id"] == "f1" and ranked[0]["status"] == "fix" and ranked[0]["score"] is None


def test_buyers_do_not_prove_demand_of_shops(voices, make_opportunity):
    s = voices("buyer", ["a", "b", "c"])
    ids = [i["signal_id"] for i in s]
    assert evaluate(make_opportunity(signal_ids=ids, segment_key="shop"), s, [])["status"] == "hypothesis"
    assert evaluate(make_opportunity(signal_ids=ids, segment_key="buyer"), s, [])["status"] == "qualified"
    assert evaluate(make_opportunity(signal_ids=ids), s, [])["status"] == "qualified"


def test_voice_of_unknown_side_is_only_adjacent(voices, make_opportunity):
    s = voices(None, ["a", "b"])
    result = evaluate(make_opportunity(signal_ids=[i["signal_id"] for i in s], segment_key="shop"), s, [])
    assert result["status"] == "adjacent" and result["target_customers"] == 0


def test_caps_ignore_the_other_side(voices, make_opportunity):
    s = voices("buyer", ["a", "b", "c", "d", "e"])
    card = make_opportunity(signal_ids=[i["signal_id"] for i in s], segment_key="shop",
                            factors={"frequency": 5, "impact": 3, "strategic_fit": 3, "effort": 3})
    assert evaluate(card, s, [])["factors"]["frequency"] == 3


def test_unknown_segment_key_is_refused(make_opportunity):
    with pytest.raises(records.RecordError, match="segment_key"):
        records.opportunity(make_opportunity(segment_key="bank"), data({"segments": SEGMENTS}))


def test_several_segments_require_a_key_everywhere(voices, make_opportunity):
    found = records.problems(data({"segments": SEGMENTS, "segment": "", "job": ""}, voices(None, ["a"]), [make_opportunity()]))
    assert any("o1" in p and "segment_key" in p for p in found) and any("наблюдени" in p for p in found)
    assert not any(p.startswith("profile.") for p in found)


@pytest.mark.parametrize("segments", ["buyer", [{"key": "a"}], [{"key": "", "name": "x", "job": "y"}],
                                      [SEGMENTS[0], SEGMENTS[0]], [1]])
def test_bad_segments_are_reported(segments):
    assert any("profile.segments" in p for p in records.problems(data({"segments": segments})))


def test_cli_checks_segment_of_signals(tmp_path, capsys, make_signal):
    root = tmp_path / "r"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    (root / "profile.json").write_text(json.dumps({**profile, "segments": SEGMENTS}), encoding="utf-8")
    batch = tmp_path / "b.jsonl"
    batch.write_text(json.dumps(make_signal(segment_key="bank")), encoding="utf-8")
    assert research.main(["--root", str(root), "add", "signals", str(batch)]) == 2
    assert "segment_key" in capsys.readouterr().err
    batch.write_text(json.dumps(make_signal(segment_key="shop")), encoding="utf-8")
    assert research.main(["--root", str(root), "add", "signals", str(batch)]) == 0


def test_report_starts_with_fixes_and_keeps_scores_in_details(voices, make_opportunity):
    s = voices(None, ["a", "b", "c", "d", "e", "f"])
    card = make_opportunity(signal_ids=[i["signal_id"] for i in s], current_state="Есть частично", solution="Сверка строк")
    html = report.render({**data(signals=s, opportunities=[card, FIX]), "coverage": []}, "2030-01-10", "Начните <с этого>")
    assert html.index("Начните &lt;с этого&gt;") < html.index("Скрытая реклама") < html.index("Надёжный экспорт")
    assert html.index("Есть частично") < html.index("Почему может не сработать") < html.index("уверенность")
    assert "Ещё 2" in html and "None" not in html


def test_report_puts_actions_and_target_segment_first(voices, make_opportunity):
    s = voices(None, ["a"], relevance="medium", summary="Похожий рынок") + voices(
        None, ["b"], evidence_class="payment", signal_type="purchase", summary="Заплатил")
    card = make_opportunity(signal_ids=[i["signal_id"] for i in s])
    html = report.render({**data(signals=s, opportunities=[card]), "coverage": []}, "2030-01-10")
    assert html.index("Заплатил") < html.index("Похожий рынок")


def test_saved_fix_is_readable_by_every_command(tmp_path, capsys):
    root, batch = tmp_path / "r", tmp_path / "f.jsonl"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    batch.write_text(json.dumps(FIX), encoding="utf-8")
    assert research.main(["--root", str(root), "add", "opportunities", str(batch)]) == 0
    assert research.main(["--root", str(root), "score"]) == 0
    assert research.main(["--root", str(root), "report", "--date", "2030-01-10", "--lead", "Главное"]) == 0
    html = (root / "runs" / "2030-01-10" / "report.html").read_text(encoding="utf-8")
    assert "Сначала исправить" in html and "Главное" in html


def test_test_plan_reads_in_working_order(make_opportunity):
    plan = {"stop": "СТОП", "days": 14, "success": "УСПЕХ", "metric": "МЕТРИКА", "audience": "КТО", "свое": "ПОЛЕ"}
    html = report.render(data(opportunities=[make_opportunity(experiment=plan)]), "2030-01-10")
    places = [html.index(word) for word in ("КТО", "МЕТРИКА", "УСПЕХ", "СТОП", "дней: 14", "ПОЛЕ")]
    assert places == sorted(places)


def test_links_in_proof_are_clickable_and_safe():
    fix = {**FIX, "proof": 'Открыта https://site.example/pricing?a=1&b=2, "><script>x</script>'}
    html = report.render(data(opportunities=[fix]), "2030-01-10")
    assert '<a href="https://site.example/pricing?a=1&amp;b=2">' in html and "<script>" not in html


def test_report_does_not_pass_buyers_off_as_shops(voices, make_opportunity):
    s = voices("buyer", ["a", "b"], summary="Слова покупателя")
    card = make_opportunity(signal_ids=[i["signal_id"] for i in s], segment_key="shop")
    html = report.render({**data({"segments": SEGMENTS}, s, [card]), "coverage": []}, "2030-01-10")
    assert "Голосов клиентов не найдено" in html and "Что говорят люди" not in html
    assert html.index("Голоса другой стороны, в оценку не входят") < html.index("Слова покупателя")


def test_check_finds_stale_segment_keys(voices, make_opportunity):
    found = records.problems(data({"segments": SEGMENTS}, voices("old", ["a"]), [make_opportunity(segment_key="shpo")]))
    assert any("o1" in p and "shpo" in p for p in found) and any("s_" in p and "old" in p for p in found)


@pytest.mark.parametrize("change", [{"decision": "test"}, {"problem": None}, {"decision": "Fix"}])
def test_hand_edited_card_is_explained_not_crashed(tmp_path, capsys, make_opportunity, change):
    root = tmp_path / "r"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    (root / "opportunities.jsonl").write_text(json.dumps(make_opportunity(**change)), encoding="utf-8")
    capsys.readouterr()
    assert research.main(["--root", str(root), "report", "--date", "2030-01-10"]) == 2
    assert "o1" in capsys.readouterr().err
    assert research.main(["--root", str(root), "check"]) == 1


def test_hand_edited_signal_is_explained_not_crashed(tmp_path, capsys, make_signal):
    root = tmp_path / "r"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    record = {**normalize_signal(make_signal()), "relevance": "High"}
    (root / "signals.jsonl").write_text(json.dumps(record), encoding="utf-8")
    capsys.readouterr()
    assert research.main(["--root", str(root), "report", "--date", "2030-01-10"]) == 2
    assert "relevance" in capsys.readouterr().err


def test_only_fixes_is_not_called_empty():
    html = report.render(data(opportunities=[FIX]), "2030-01-10")
    assert "Значимых сигналов нет" not in html and "Идей с доказательствами пока нет" in html
