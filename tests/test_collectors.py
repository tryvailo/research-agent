import json
import urllib.error

import pytest

import collect
import collectors

TODAY = "2030-01-10"


def appstore_page():
    review = {"$kind": "Review", "id": "77", "title": "Плохо", "contents": "Потерял запись", "rating": "1",
              "reviewerName": "Ann", "date": "2029-12-01T10:00:00.000Z"}
    data = {"data": [{"shelf": {"items": [{"review": review}, {"review": review}]}}]}
    return '<script type="application/json" id="serialized-server-data">%s</script>' % json.dumps(data)


def test_appstore_reviews_are_parsed_once():
    found = collectors.parse_appstore(appstore_page(), "https://apps.apple.com/us/app/id5", "Rival", TODAY)
    assert len(found) == 1
    assert found[0]["native_id"] == "77" and found[0]["rating"] == 1 and found[0]["published_at"] == "2029-12-01"


def test_changed_page_is_an_error_not_an_empty_result():
    with pytest.raises(collectors.CollectError):
        collectors.parse_appstore("<html></html>", "https://apps.apple.com/us/app/id5", "Rival", TODAY)
    with pytest.raises(collectors.CollectError):
        collectors.parse_appsumo("<html></html>", "rival", "reviews", TODAY)


def test_appsumo_keeps_buyers_and_drops_replies():
    comment = {"id": 9, "comment": "<p>Нет выгрузки</p>", "title": "Жаль", "rating": 2, "user": {"username": "bob"},
               "submit_date": "Dec. 18, 2029, 4:32 p.m.", "url_path_suffix": "reviews/zhal-9/",
               "children": [{"id": 10, "comment": "Спасибо", "user": {"username": "founder"}}]}
    page = '<script id="__NEXT_DATA__" type="application/json">%s</script>' % json.dumps(
        {"props": {"pageProps": {"comments": {"comments": [comment]}, "deal": {"top_5_reviews": [comment]}}}})
    found = collectors.parse_appsumo(page, "rival", "reviews", TODAY)
    assert [f["native_id"] for f in found] == ["9"]
    assert found[0]["text"] == "Нет выгрузки" and found[0]["published_at"] == "2029-12-18"
    assert found[0]["url"] == "https://appsumo.com/products/rival/reviews/zhal-9/"


def test_github_drops_maintainers_and_bots():
    def issue(number, login, association):
        return {"number": number, "title": "t", "body": "b", "html_url": "https://github.com/o/r/issues/%d" % number,
                "created_at": "2029-12-01T00:00:00Z", "state": "open", "comments": 2, "user": {"login": login},
                "author_association": association, "reactions": {"total_count": 4}}

    payload = {"items": [issue(1, "ann", "NONE"), issue(2, "boss", "MEMBER"), issue(3, "x[bot]", "NONE")]}
    found = collectors.parse_github(json.dumps(payload), "o/r", TODAY)
    assert [f["native_id"] for f in found] == ["1"] and found[0]["engagement"] == "реакций 4, комментариев 2"


def test_hacker_news_text_is_plain():
    hit = {"objectID": "5", "author": "ann", "created_at": "2029-12-01T00:00:00Z", "comment_text": "<p>It&#x27;s bad"}
    found = collectors.parse_hn(json.dumps({"hits": [hit]}), "Rival", TODAY)
    assert found[0]["text"] == "It's bad" and found[0]["url"] == "https://news.ycombinator.com/item?id=5"


def test_labels_make_signals_without_raw_text():
    candidate = collectors.parse_appstore(appstore_page(), "https://apps.apple.com/us/app/id5", "Rival", TODAY)[0]
    label = {"candidate_id": candidate["candidate_id"], "evidence_class": "voice", "signal_type": "complaint",
             "relevance": "high", "summary": "Потеря записи"}
    signals, skipped = collectors.apply_labels([candidate, {**candidate, "candidate_id": "c_other"}], [label])
    assert skipped == 1 and signals[0]["summary"] == "Потеря записи" and signals[0]["author"] == "Ann"
    assert not {"text", "title", "candidate_id"} & set(signals[0])
    with pytest.raises(collectors.CollectError, match="c_wrong"):
        collectors.apply_labels([candidate], [{**label, "candidate_id": "c_wrong"}])


def fake_web(pages, calls):
    def opener(url, _headers):
        calls.append(url)
        for part, answer in pages.items():
            if part in url:
                if isinstance(answer, int):
                    raise urllib.error.HTTPError(url, answer, "no", None, None)
                return answer
        raise urllib.error.HTTPError(url, 404, "missing", None, None)
    return opener


def run(tmp_path, capsys, monkeypatch, pages, *args):
    calls = []
    monkeypatch.setattr(collect, "open_url", fake_web(pages, calls))
    out = tmp_path / "c.jsonl"
    code = collect.main([*args, "--out", str(out)])
    shown = capsys.readouterr()
    return code, shown.out, shown.err, calls, out


def test_cli_collects_and_suggests_coverage(tmp_path, capsys, monkeypatch):
    pages = {"robots.txt": "User-agent: *\nDisallow: /private", "/us/app/": appstore_page(), "/gb/app/": 403}
    code, out, _, _, path = run(tmp_path, capsys, monkeypatch, pages,
                                "appstore", "--app", "5", "--product", "Rival", "--countries", "us,gb")
    coverage = json.loads(out)["coverage"]
    assert code == 0 and coverage["status"] == "partial" and coverage["found"] == 1
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.parametrize("robots", ["User-agent: *\nDisallow: /", 403])
def test_forbidden_site_is_never_requested(tmp_path, capsys, monkeypatch, robots):
    code, out, _, calls, _ = run(tmp_path, capsys, monkeypatch, {"robots.txt": robots, "/products/": "x"},
                                 "appsumo", "--product", "rival")
    assert code == 0 and json.loads(out)["coverage"]["status"] == "unavailable"
    assert all(url.endswith("robots.txt") for url in calls)


@pytest.mark.parametrize("args", [
    ("appstore", "--app", "5/../x", "--product", "R"), ("appsumo", "--product", "../x"),
    ("github", "--repo", "not-a-repo"), ("appstore", "--app", "5", "--product", "R", "--countries", "usa")])
def test_bad_arguments_are_refused(tmp_path, capsys, monkeypatch, args):
    code, _, err, calls, _ = run(tmp_path, capsys, monkeypatch, {}, *args)
    assert code == 2 and err.startswith("Ошибка:") and calls == []


def test_same_review_repeated_on_pages_is_one_voice(tmp_path, capsys, monkeypatch):
    full = {"id": 9, "comment": "Нет выгрузки", "title": "", "rating": 2, "user": {"username": "bob"},
            "submit_date": "Dec. 18, 2099, 4:32 p.m.", "url_path_suffix": "reviews/zhal-9/"}
    short = {"id": 9, "comment": "Нет выгрузки", "title": "Жаль", "rating": 2, "user": {"username": "bob"}}
    page = '<script id="__NEXT_DATA__">%s</script>' % json.dumps({"props": {"top": [short], "comments": [full]}})
    code, out, _, _, path = run(tmp_path, capsys, monkeypatch, {"robots.txt": "", "/products/": page},
                                "appsumo", "--product", "rival")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert code == 0 and json.loads(out)["coverage"]["found"] == len(rows) == 1
    assert rows[0]["published_at"] == "2099-12-18" and rows[0]["url"].endswith("zhal-9/")
