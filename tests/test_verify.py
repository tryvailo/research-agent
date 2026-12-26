import json

import pytest

import records
import report
import research
import rivals
import verify
from scoring import evaluate
from signals import merge_signals, normalize_signal

DAY = "2030-01-11"


def data(signals=(), opportunities=(), **changes):
    return {"profile": {"segment": "a", "job": "b", "market": "c"}, "signals": list(signals),
            "opportunities": list(opportunities), "experiments": [], "coverage": [{"source": "x"}] if signals else [], **changes}


@pytest.fixture
def voices(make_signal):
    def build(*names, **changes):
        return [normalize_signal(make_signal(native_id=n, author=n, summary="слова " + n, **changes)) for n in names]

    return build


def ids(items):
    return [s["signal_id"] for s in items]


def mark(signals, result, *targets, note=""):
    return verify.apply(signals, [{"signal_id": i, "result": result, "note": note} for i in targets], DAY)


def test_every_shown_voice_of_active_card_must_be_rechecked(voices, make_opportunity):
    s = voices("a", "b", "c", "d", "e", "f")
    todo = verify.pending(data(s, [make_opportunity(signal_ids=ids(s))]))
    assert len(todo) == 4 and {"signal_id", "url", "summary", "opportunities"} <= set(todo[0])


def test_postponed_and_fix_cards_need_no_recheck(voices, make_opportunity):
    s = voices("a")
    fix = {"opportunity_id": "f", "title": "t", "problem": "p", "proof": "x", "solution": "s", "decision": "Fix", "mode": "features"}
    assert verify.pending(data(s, [make_opportunity(signal_ids=ids(s), decision="Defer"), fix])) == []


def test_shared_voice_is_rechecked_once(voices, make_opportunity):
    s = voices("a")
    cards = [make_opportunity(signal_ids=ids(s)), make_opportunity(opportunity_id="o2", signal_ids=ids(s))]
    assert [t["opportunities"] for t in verify.pending(data(s, cards))] == [["o1", "o2"]]


def test_check_names_the_unverified(voices, make_opportunity):
    s = voices("a", "b")
    card = make_opportunity(signal_ids=ids(s))
    assert any("verify" in p and "2" in p for p in records.problems(data(s, [card])))
    assert records.problems(data(mark(s, "confirmed", *ids(s)), [card])) == []


def test_wrong_voice_stops_counting_everywhere(voices, make_opportunity):
    s = voices("a", "b", subject="Alpha")
    card = make_opportunity(signal_ids=ids(s))
    assert evaluate(card, s, [])["status"] == "qualified"
    after = mark(s, "wrong", ids(s)[0], note="Это цитата другого человека")
    assert evaluate(card, after, [])["status"] == "hypothesis"
    profile = {"competitors": [{"name": "Alpha", "type": "direct"}]}
    assert rivals.summary({"profile": profile, "signals": after})["rivals"][0]["unhappy"] == 1
    html = report.render({**data(after, [card]), "coverage": []}, DAY)
    assert "слова a" not in html and "слова b" in html


def test_next_voice_takes_the_place_of_the_wrong_one(voices, make_opportunity):
    s = voices("a", "b", "c", "d", "e")
    card = make_opportunity(signal_ids=ids(s))
    first = verify.pending(data(s, [card]))
    after = verify.apply(s, [{"signal_id": first[0]["signal_id"], "result": "wrong", "note": "x"}]
                         + [{"signal_id": t["signal_id"], "result": "confirmed"} for t in first[1:]], DAY)
    assert len(verify.pending(data(after, [card]))) == 1


def test_vanished_page_counts_but_is_visible(voices, make_opportunity):
    s = voices("a", "b")
    after = mark(s, "gone", *ids(s), note="HTTP 404")
    card = make_opportunity(signal_ids=ids(s))
    assert evaluate(card, after, [])["status"] == "qualified"
    assert "источник больше не открывается" in report.render({**data(after, [card]), "coverage": []}, DAY)


@pytest.mark.parametrize("bad", [{"signal_id": "s_none", "result": "confirmed"}, {"signal_id": "?", "result": "да"},
                                 {"signal_id": "?", "result": "wrong"}, {"signal_id": "?", "result": "gone", "note": " "},
                                 {"result": "confirmed"}, {"signal_id": ["x"], "result": "confirmed"}])
def test_bad_results_are_refused_as_a_whole(voices, bad):
    s = voices("a")
    bad = {**bad, "signal_id": s[0]["signal_id"]} if bad.get("signal_id") == "?" else bad
    with pytest.raises(verify.VerifyError):
        verify.apply(s, [bad], DAY)


def test_changed_record_must_be_rechecked(make_signal, voices):
    s = mark(voices("a"), "confirmed", *ids(voices("a")))
    same = normalize_signal(make_signal(native_id="a", author="a", summary="слова a", checked_at="2030-02-01"))
    assert merge_signals(s, [same])[0][0]["verification"]["result"] == "confirmed"
    other = normalize_signal(make_signal(native_id="a", author="a", summary="другое", checked_at="2030-02-01"))
    assert merge_signals(s, [other])[0][0].get("verification") is None


def test_collector_cannot_mark_its_own_record(make_signal):
    assert "verification" not in normalize_signal(make_signal(verification={"result": "confirmed"}))


def test_damaged_verification_does_not_crash(voices, make_opportunity):
    s = [{**voices("a")[0], "verification": "да"}]
    assert verify.pending(data(s, [make_opportunity(signal_ids=ids(s))])) != []


def start(tmp_path, capsys):
    root = tmp_path / "r"
    research.main(["--root", str(root), "init", "--name", "X", "--kind", "product"])
    capsys.readouterr()
    return root


def test_verify_command_lists_and_saves(tmp_path, capsys, make_signal, make_opportunity):
    root, batch = start(tmp_path, capsys), tmp_path / "b.jsonl"
    batch.write_text(json.dumps(make_signal()), encoding="utf-8")
    research.main(["--root", str(root), "add", "signals", str(batch)])
    signal_id = json.loads(capsys.readouterr().out)["added"][0]
    batch.write_text(json.dumps(make_opportunity(signal_ids=[signal_id])), encoding="utf-8")
    research.main(["--root", str(root), "add", "opportunities", str(batch)])
    capsys.readouterr()
    research.main(["--root", str(root), "verify"])
    assert json.loads(capsys.readouterr().out)[0]["signal_id"] == signal_id
    batch.write_text(json.dumps({"signal_id": signal_id, "result": "confirmed"}), encoding="utf-8")
    assert research.main(["--root", str(root), "verify", "--results", str(batch)]) == 0
    assert json.loads(capsys.readouterr().out) == {"confirmed": 1, "wrong": 0, "gone": 0, "left": 0}


def test_open_steps_of_the_plan_block_the_finish(tmp_path, capsys):
    root = start(tmp_path, capsys)
    assert "- [ ]" in (root / "plan.md").read_text(encoding="utf-8")
    research.main(["--root", str(root), "check"])
    assert "plan.md" in capsys.readouterr().out
    text = (root / "plan.md").read_text(encoding="utf-8").replace("- [ ]", "- [x]")
    (root / "plan.md").write_text(text, encoding="utf-8")
    research.main(["--root", str(root), "check"])
    assert "plan.md" not in capsys.readouterr().out


def test_old_base_without_plan_still_works(tmp_path, capsys):
    root = start(tmp_path, capsys)
    (root / "plan.md").unlink()
    research.main(["--root", str(root), "check"])
    assert "plan.md" not in capsys.readouterr().out


@pytest.mark.parametrize("field, value", [("subject", "Alpha"), ("relevance", "medium"), ("segment_key", "shop"),
                                          ("cause", "bug"), ("themes", ["цена"])])
def test_corrected_record_gets_a_new_chance(make_signal, field, value):
    old = normalize_signal(make_signal(subject="Beta"))
    marked = mark([old], "wrong", old["signal_id"], note="другой продукт")
    fresh = normalize_signal(make_signal(**{"subject": "Beta", field: value, "checked_at": "2030-02-01"}))
    assert not merge_signals(marked, [fresh])[0][0].get("verification")


def test_wrong_voice_leaves_statistics_and_unlisted_rivals(voices):
    s = voices("a", "b", subject="Beta")
    after = mark(s, "wrong", ids(s)[0], note="x")
    numbers = report.stats(after)
    assert (numbers["total"], numbers["first_party"], numbers["by_subject"], numbers["wrong"]) == (1, 1, {"Beta": 1}, 1)
    everything = mark(s, "wrong", *ids(s), note="x")
    assert rivals.summary({"profile": {}, "signals": everything})["unlisted"] == []


def test_counter_voices_are_rechecked_and_wrong_ones_do_not_replace_critique(voices, make_opportunity):
    s = voices("a", "b")
    card = make_opportunity(signal_ids=ids(s)[:1], counter_signal_ids=ids(s)[1:])
    assert {t["signal_id"] for t in verify.pending(data(s, [card]))} == set(ids(s))
    bare = {k: v for k, v in card.items() if k != "counter_search"}
    after = mark(mark(s, "confirmed", ids(s)[0]), "wrong", ids(s)[1], note="x")
    assert any("counter_search" in p for p in records.problems(data(after, [bare])))


def test_find_shows_the_verdict(tmp_path, capsys, make_signal):
    root, batch = start(tmp_path, capsys), tmp_path / "b.jsonl"
    batch.write_text(json.dumps(make_signal()), encoding="utf-8")
    research.main(["--root", str(root), "add", "signals", str(batch)])
    signal_id = json.loads(capsys.readouterr().out)["added"][0]
    batch.write_text(json.dumps({"signal_id": signal_id, "result": "wrong", "note": "цитата"}), encoding="utf-8")
    research.main(["--root", str(root), "verify", "--results", str(batch)])
    capsys.readouterr()
    research.main(["--root", str(root), "find"])
    assert json.loads(capsys.readouterr().out)[0]["verification"]["result"] == "wrong"


@pytest.mark.parametrize("change", [{"signal_ids": None}, {"decision": []}])
def test_verify_explains_hand_edited_card(tmp_path, capsys, make_opportunity, change):
    root = start(tmp_path, capsys)
    (root / "opportunities.jsonl").write_text(json.dumps(make_opportunity(**change)), encoding="utf-8")
    assert research.main(["--root", str(root), "verify"]) == 2
    assert "Ошибка" in capsys.readouterr().err


def test_verify_explains_hand_edited_signal(tmp_path, capsys, voices, make_opportunity):
    root = start(tmp_path, capsys)
    s = [{**voices("a")[0], "relevance": "High"}]
    (root / "signals.jsonl").write_text(json.dumps(s[0]), encoding="utf-8")
    (root / "opportunities.jsonl").write_text(json.dumps(make_opportunity(signal_ids=ids(s))), encoding="utf-8")
    assert research.main(["--root", str(root), "verify"]) == 2 and "relevance" in capsys.readouterr().err
