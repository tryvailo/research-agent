import json
import subprocess
import sys
from pathlib import Path

import pytest

import research


def run(capsys, *args):
    code = research.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def write_jsonl(path, items):
    path.write_text("\n".join(json.dumps(i, ensure_ascii=False) for i in items), encoding="utf-8")
    return str(path)


@pytest.fixture
def workspace(tmp_path, capsys):
    root = tmp_path / "research"
    assert run(capsys, "--root", str(root), "init", "--name", "Demo", "--kind", "product")[0] == 0
    return root


def add_two(workspace, tmp_path, capsys, make_signal):
    items = [make_signal(native_id=str(i), author="u%d" % i) for i in range(2)]
    code, out, _ = run(capsys, "--root", str(workspace), "add", "signals", write_jsonl(tmp_path / "s.jsonl", items))
    assert code == 0
    return json.loads(out)["added"]


def test_init_creates_base_and_never_overwrites(workspace, capsys):
    assert (workspace / "profile.json").exists() and (workspace / "scope.md").exists()
    (workspace / "scope.md").write_text("моё", encoding="utf-8")
    assert run(capsys, "--root", str(workspace), "init", "--name", "Other", "--kind", "market")[0] == 0
    assert (workspace / "scope.md").read_text(encoding="utf-8") == "моё"
    assert json.loads((workspace / "profile.json").read_text(encoding="utf-8"))["name"] == "Demo"


def test_commands_need_init(tmp_path, capsys):
    code, _, err = run(capsys, "--root", str(tmp_path / "none"), "stats")
    assert code == 2 and "init" in err


def test_bad_batch_is_atomic(workspace, tmp_path, capsys, make_signal):
    path = write_jsonl(tmp_path / "s.jsonl", [make_signal(), make_signal(url="nope", native_id="2")])
    code, _, err = run(capsys, "--root", str(workspace), "add", "signals", path)
    assert code == 2 and "строка 2" in err
    assert (workspace / "signals.jsonl").read_text(encoding="utf-8") == ""


def test_broken_json_is_reported(workspace, tmp_path, capsys):
    path = tmp_path / "s.jsonl"
    path.write_text("{oops", encoding="utf-8")
    code, _, err = run(capsys, "--root", str(workspace), "add", "signals", str(path))
    assert code == 2 and "строка 1" in err


def test_full_cycle(workspace, tmp_path, capsys, make_signal, make_opportunity):
    root = str(workspace)
    signal_ids = add_two(workspace, tmp_path, capsys, make_signal)
    card = make_opportunity(signal_ids=signal_ids, title="<script>alert(1)</script>")
    assert run(capsys, "--root", root, "add", "opportunities", write_jsonl(tmp_path / "o.jsonl", [card]))[0] == 0
    coverage = {"source": "forum", "pass": "complaints", "status": "ok", "period_from": "2029-01-01",
                "period_to": "2030-01-10", "found": 2, "checked_at": "2030-01-10"}
    assert run(capsys, "--root", root, "add", "coverage", write_jsonl(tmp_path / "c.jsonl", [coverage]))[0] == 0
    code, out, _ = run(capsys, "--root", root, "score")
    assert code == 0 and json.loads(out)[0]["status"] == "qualified"
    assert "profile.segment" in run(capsys, "--root", root, "check")[1]
    profile = json.loads((workspace / "profile.json").read_text(encoding="utf-8"))
    filled = {**profile, "segment": "бухгалтеры", "job": "сдать отчёт", "market": "UK",
              "competitors": [{"name": "Rival", "type": "direct", "complaints_note": "Прочитано 20 отзывов, жалоб нет"}]}
    (workspace / "profile.json").write_text(json.dumps(filled), encoding="utf-8")
    plan = workspace / "plan.md"
    plan.write_text(plan.read_text(encoding="utf-8").replace("- [ ]", "- [x]"), encoding="utf-8")
    assert "verify" in run(capsys, "--root", root, "check")[1]
    checked = [{"signal_id": i, "result": "confirmed"} for i in signal_ids]
    assert run(capsys, "--root", root, "verify", "--results", write_jsonl(tmp_path / "v.jsonl", checked))[0] == 0
    assert run(capsys, "--root", root, "check")[0] == 0
    code, out, _ = run(capsys, "--root", root, "report", "--date", "2030-01-10")
    html = (workspace / "runs" / "2030-01-10" / "report.html").read_text(encoding="utf-8")
    assert code == 0 and "<script>" not in html and "https://forum.example/t/1" in html
    experiment = {"experiment_id": "e1", "opportunity_id": "o1", "result": "rejected", "date": "2030-02-01",
                  "metric": "покупки", "learned": "не платят"}
    assert run(capsys, "--root", root, "add", "experiments", write_jsonl(tmp_path / "e.jsonl", [experiment]))[0] == 0
    assert json.loads(run(capsys, "--root", root, "score")[1])[0]["status"] == "rejected"


def test_opportunity_with_unknown_signal_is_refused(workspace, tmp_path, capsys, make_opportunity):
    path = write_jsonl(tmp_path / "o.jsonl", [make_opportunity(signal_ids=["s_nope"])])
    code, _, err = run(capsys, "--root", str(workspace), "add", "opportunities", path)
    assert code == 2 and "s_nope" in err


def test_opportunity_with_unknown_counter_signal_is_refused(workspace, tmp_path, capsys, make_opportunity):
    path = write_jsonl(tmp_path / "o.jsonl", [make_opportunity(counter_signal_ids=["s_gone"])])
    code, _, err = run(capsys, "--root", str(workspace), "add", "opportunities", path)
    assert code == 2 and "s_gone" in err


def test_check_flags_missing_critique(workspace, tmp_path, capsys, make_signal, make_opportunity):
    signal_ids = add_two(workspace, tmp_path, capsys, make_signal)
    path = write_jsonl(tmp_path / "o.jsonl", [make_opportunity(signal_ids=signal_ids, critique="")])
    assert run(capsys, "--root", str(workspace), "add", "opportunities", path)[0] == 0
    code, out, _ = run(capsys, "--root", str(workspace), "check")
    assert code == 1 and "critique" in out


def test_watermark_moves_only_on_full_coverage(workspace, tmp_path, capsys):
    base = {"source": "x", "pass": "p", "period_from": "2030-01-01", "found": 0}
    rows = [
        {**base, "status": "ok", "period_to": "2030-01-08", "checked_at": "2030-01-08"},
        {**base, "status": "unavailable", "period_to": "2030-01-15", "checked_at": "2030-01-15", "note": "вход"},
    ]
    run(capsys, "--root", str(workspace), "add", "coverage", write_jsonl(tmp_path / "c.jsonl", rows))
    out = json.loads(run(capsys, "--root", str(workspace), "watermarks")[1])
    assert out == [{"source": "x", "pass": "p", "covered_to": "2030-01-08", "last_status": "unavailable"}]


def test_stats_report_denominators(workspace, tmp_path, capsys, make_signal):
    add_two(workspace, tmp_path, capsys, make_signal)
    out = json.loads(run(capsys, "--root", str(workspace), "stats")[1])
    assert out["total"] == 2 and out["by_source"] == {"forum": 2}
    assert out["first_party"] == 2 and out["independent_sources"] == 2


def test_empty_report_is_valid(workspace, capsys):
    code, _, _ = run(capsys, "--root", str(workspace), "report", "--date", "2030-01-10")
    html = (workspace / "runs" / "2030-01-10" / "report.html").read_text(encoding="utf-8")
    assert code == 0 and "Значимых сигналов нет" in html


def test_report_rejects_path_in_date(workspace, capsys):
    assert run(capsys, "--root", str(workspace), "report", "--date", "../../x")[0] == 2


def test_parallel_adds_lose_nothing(workspace, tmp_path, make_signal):
    script = Path(research.__file__)
    files = [write_jsonl(tmp_path / ("p%d.jsonl" % i), [make_signal(native_id=str(i))]) for i in range(12)]
    jobs = [subprocess.Popen([sys.executable, str(script), "--root", str(workspace), "add", "signals", f],
                             stdout=subprocess.DEVNULL) for f in files]
    assert [job.wait() for job in jobs] == [0] * 12
    assert len((workspace / "signals.jsonl").read_text(encoding="utf-8").splitlines()) == 12


@pytest.mark.parametrize("collection,row", [
    ("coverage", {"source": "x", "pass": "p", "status": []}),
    ("opportunities", {"decision": []}),
])
def test_wrong_types_exit_cleanly(workspace, tmp_path, capsys, make_opportunity, collection, row):
    row = make_opportunity(**row) if collection == "opportunities" else row
    code, _, err = run(capsys, "--root", str(workspace), "add", collection, write_jsonl(tmp_path / "x.jsonl", [row]))
    assert code == 2 and err.startswith("Ошибка:")


@pytest.mark.parametrize("name", ["signals", "opportunities", "experiments", "coverage"])
def test_hand_edited_base_is_reported(workspace, capsys, name):
    (workspace / (name + ".jsonl")).write_text('{"source": "x"}\n', encoding="utf-8")
    code, _, err = run(capsys, "--root", str(workspace), "stats")
    assert code == 2 and name + ".jsonl" in err


def test_broken_unicode_names_the_line_and_leaves_no_files(workspace, tmp_path, capsys, make_signal):
    path = tmp_path / "s.jsonl"
    path.write_text(json.dumps(make_signal(summary="cut \ud83d")), encoding="utf-8")
    code, _, err = run(capsys, "--root", str(workspace), "add", "signals", str(path))
    assert code == 2 and "строка 1" in err
    assert not list(workspace.glob(".tmp-*"))


def coverage_row(start, end, status="ok", source="x"):
    row = {"source": source, "pass": "p", "status": status, "period_from": start, "period_to": end,
           "found": 0, "checked_at": end}
    return row if status == "ok" else {**row, "note": "нет доступа"}


def test_gap_in_coverage_stays_visible_until_filled(workspace, tmp_path, capsys):
    def covered(rows):
        run(capsys, "--root", str(workspace), "add", "coverage", write_jsonl(tmp_path / "c.jsonl", rows))
        return json.loads(run(capsys, "--root", str(workspace), "watermarks")[1])

    first = covered([coverage_row("2030-01-01", "2030-01-08", source="Reddit"),
                     coverage_row("2030-01-08", "2030-01-15", "partial", source="reddit "),
                     coverage_row("2030-01-15", "2030-01-22", source="reddit")])
    assert len(first) == 1 and first[0]["covered_to"] == "2030-01-08"
    assert covered([coverage_row("2030-01-08", "2030-01-15", source="reddit")])[0]["covered_to"] == "2030-01-22"


def test_report_shows_segment_and_niche_fields(workspace, tmp_path, capsys, make_opportunity):
    factors = dict(repeatability=2, economic_value=2, buyer_access=2, common_core=2, differentiation=2, delivery_ease=2)
    card = make_opportunity(mode="niches", factors=factors, price_hypothesis="£500", mvp="Сверка CSV")
    run(capsys, "--root", str(workspace), "add", "opportunities", write_jsonl(tmp_path / "o.jsonl", [card]))
    run(capsys, "--root", str(workspace), "report", "--date", "2030-01-10")
    html = (workspace / "runs" / "2030-01-10" / "report.html").read_text(encoding="utf-8")
    assert "£500" in html and "Сверка CSV" in html and "порог остановки" in html and "stop:" not in html


def test_report_separates_work_from_messages(workspace, tmp_path, capsys, make_opportunity):
    cards = [make_opportunity(), make_opportunity(opportunity_id="o2", decision="Position", title="Сказать")]
    run(capsys, "--root", str(workspace), "add", "opportunities", write_jsonl(tmp_path / "o.jsonl", cards))
    run(capsys, "--root", str(workspace), "report", "--date", "2030-01-10")
    html = (workspace / "runs" / "2030-01-10" / "report.html").read_text(encoding="utf-8")
    assert html.index("Сделать или проверить") < html.index("Рассказать о том, что уже есть")


def test_stats_count_signals_older_than_period(workspace, tmp_path, capsys, make_signal):
    rows = [make_signal(native_id="new", published_at="2029-06-01"),
            make_signal(native_id="old", published_at="2028-06-01"),
            make_signal(native_id="none", published_at=None)]
    run(capsys, "--root", str(workspace), "add", "signals", write_jsonl(tmp_path / "s.jsonl", rows))
    out = json.loads(run(capsys, "--root", str(workspace), "stats")[1])
    assert out["older_than_period"] == 1 and out["undated"] == 1


@pytest.mark.parametrize("changes,expected", [
    ({"factor_notes": {}}, "factor_notes.strategic_fit"),
    ({"factor_notes": {"strategic_fit": "да"}}, "factor_notes.effort"),
    ({"counter_search": ""}, "counter_signal_ids"),
    ({"decision": "Build"}, "Build"),
])
def test_check_enforces_the_method(workspace, tmp_path, capsys, make_signal, make_opportunity, changes, expected):
    signal_ids = add_two(workspace, tmp_path, capsys, make_signal)
    path = write_jsonl(tmp_path / "o.jsonl", [make_opportunity(signal_ids=signal_ids, **changes)])
    assert run(capsys, "--root", str(workspace), "add", "opportunities", path)[0] == 0
    code, out, _ = run(capsys, "--root", str(workspace), "check")
    assert code == 1 and expected in out


def test_find_lists_signals_by_theme_and_text(workspace, tmp_path, capsys, make_signal):
    rows = [make_signal(native_id="1", themes=["экспорт"]), make_signal(native_id="2", summary="Нет тёмной темы")]
    run(capsys, "--root", str(workspace), "add", "signals", write_jsonl(tmp_path / "s.jsonl", rows))
    by_theme = json.loads(run(capsys, "--root", str(workspace), "find", "--theme", "Экспорт")[1])
    by_text = json.loads(run(capsys, "--root", str(workspace), "find", "--text", "тёмной")[1])
    assert len(by_theme) == len(by_text) == 1 and by_theme[0]["signal_id"] != by_text[0]["signal_id"]
