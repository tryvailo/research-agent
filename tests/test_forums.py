import json

import pytest

import collect
import collectors

TODAY = "2030-01-10"
URL = "https://forum.example/t/buy-now/77"


def post(number, author, cooked, day="2029-12-01", **extra):
    return {"id": 1000 + number, "post_number": number, "username": author, "cooked": cooked,
            "created_at": day + "T10:00:00.000Z", "post_type": 1, **extra}


def topic(posts, count=None):
    return json.dumps({"id": 77, "slug": "buy-now", "title": "Buy now", "posts_count": count or len(posts),
                       "chunk_size": 20, "post_stream": {"posts": posts}})


NESTED = ('<aside class="quote"><blockquote><aside class="quote"><blockquote><p>Как проходит таможня?</p></blockquote>'
          '</aside><p>Заказал, намного дешевле</p></blockquote></aside><p>Мои застряли в порту</p>')


def test_quoted_words_are_not_credited_to_the_replier():
    found = collectors.parse_discourse(topic([post(85, "julian", NESTED)]), "https://forum.example", "X", TODAY)
    assert found[0]["author"] == "julian" and found[0]["text"] == "Мои застряли в порту"
    assert "Заказал, намного дешевле" in found[0]["quoted"]


def test_post_has_own_link_and_date():
    found = collectors.parse_discourse(topic([post(3, "ann", "<p>Нет в продаже</p>")]), "https://forum.example", "X", TODAY)
    assert found[0]["url"] == URL + "/3" and found[0]["native_id"] == "77-3"
    assert found[0]["published_at"] == "2029-12-01" and found[0]["source"] == "forum.example"


def test_posts_without_own_words_and_service_posts_are_dropped():
    posts = [post(1, "ann", "<aside><blockquote>Чужое</blockquote></aside>"), post(2, "bot", "<p>Закрыто</p>", post_type=3)]
    assert collectors.parse_discourse(topic(posts), "https://forum.example", "X", TODAY) == []


def test_unclosed_and_extra_tags_do_not_swallow_the_reply():
    found = collectors.parse_discourse(topic([post(1, "ann", "</blockquote><p>Моё</p>")]), "https://forum.example", "X", TODAY)
    assert found[0]["text"] == "Моё"


def test_broken_quote_mark_does_not_pass_as_own_words():
    page = "<p>Чужие слова [/quote]</p><p>Мои слова</p>"
    found = collectors.parse_discourse(topic([post(1, "ann", page)]), "https://forum.example", "X", TODAY)
    assert found[0]["text"] == "Мои слова" and "Чужие слова" in found[0]["quoted"]


def test_unclosed_quote_mark_is_not_trusted():
    page = '<p>Согласен</p><p>[quote="bob, post:2"]</p><p>Я заплатил $500</p><p>ок</p>'
    found = collectors.parse_discourse(topic([post(1, "ann", page)]), "https://forum.example", "X", TODAY)
    assert found[0]["text"] == "Согласен" and "$500" in found[0]["quoted"]


def test_changed_answer_is_an_error():
    with pytest.raises(collectors.CollectError):
        collectors.parse_discourse('{"errors": []}', "https://forum.example", "X", TODAY)


def test_quote_text_never_reaches_the_base():
    items = collectors.parse_discourse(topic([post(85, "julian", NESTED)]), "https://forum.example", "X", TODAY)
    signals, _ = collectors.apply_labels(items, [{"candidate_id": items[0]["candidate_id"], "summary": "Застряло"}])
    assert "quoted" not in signals[0] and "text" not in signals[0]


@pytest.fixture
def forum(monkeypatch):
    calls = []

    def install(count, robots="", broken=()):
        def answer(url, _headers):
            calls.append(url)
            if url.endswith("robots.txt"):
                return robots
            page = int(url.rsplit("page=", 1)[1])
            if page in broken:
                raise OSError("обрыв")
            first = (page - 1) * 20 + 1
            return topic([post(n, "u%d" % n, "<p>текст %d</p>" % n) for n in range(first, min(first + 20, count + 1))], count)

        monkeypatch.setattr(collect, "open_url", answer)
        monkeypatch.setattr(collect.time, "sleep", lambda _: None)
        return calls

    return install


def run(tmp_path, capsys, *extra, url=URL):
    out = tmp_path / "c.jsonl"
    code = collect.main(["discourse", "--url", url, "--product", "X", "--since", "2029-01-01", "--out", str(out), *extra])
    shown = capsys.readouterr()
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
    return code, shown, rows


def test_whole_thread_is_read_page_by_page(tmp_path, capsys, forum):
    forum(45)
    code, shown, rows = run(tmp_path, capsys, url=URL + "/40?u=me")
    coverage = json.loads(shown.out)["coverage"]
    assert code == 0 and len(rows) == 45 and coverage["found"] == 45 and coverage["source"] == "forum.example"


def test_long_thread_keeps_newest_pages_and_says_so(tmp_path, capsys, forum):
    calls = forum(1000)
    _, shown, rows = run(tmp_path, capsys, "--pages", "2")
    assert {r["native_id"] for r in rows} >= {"77-1000", "77-961"} and len(calls) <= 5
    assert "из 1000" in json.loads(shown.out)["coverage"]["note"]


def test_failed_page_is_reported(tmp_path, capsys, forum):
    forum(45, broken=(2,))
    _, shown, rows = run(tmp_path, capsys)
    assert len(rows) == 25 and "нет ответа" in json.loads(shown.out)["coverage"]["note"]


def test_forbidden_forum_is_not_read(tmp_path, capsys, forum):
    calls = forum(45, robots="User-agent: *\nDisallow: /t/")
    _, shown, rows = run(tmp_path, capsys)
    assert rows == [] and json.loads(shown.out)["coverage"]["status"] == "unavailable"
    assert all(c.endswith("robots.txt") for c in calls)


@pytest.mark.parametrize("url", ["http://forum.example/t/x/1", "https://forum.example/c/news", "file:///etc/passwd", "https://forum.example/t/x"])
def test_other_addresses_are_refused(tmp_path, capsys, forum, url):
    calls = forum(1)
    code, shown, _ = run(tmp_path, capsys, url=url)
    assert code == 2 and "Ошибка" in shown.err and calls == []


@pytest.mark.parametrize("url, source, address", [
    ("https://Forum.Example/t/x/77", "forum.example", "https://forum.example/t/77.json?page=1"),
    ("https://www.forum.example/t/77", "forum.example", "https://www.forum.example/t/77.json?page=1"),
    ("https://site.example/forum/t/x/77/5", "site.example", "https://site.example/forum/t/77.json?page=1"),
    ("https://форум.рф/t/x/77", "форум.рф", "https://xn--l1adgmc.xn--p1ai/t/77.json?page=1")])
def test_common_forum_addresses_work(tmp_path, capsys, forum, url, source, address):
    calls = forum(3)
    code, shown, rows = run(tmp_path, capsys, url=url)
    assert code == 0 and address in calls and rows[0]["source"] == source
    assert json.loads(shown.out)["coverage"]["source"] == source
