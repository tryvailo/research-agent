import pytest

from signals import SignalError, canonical_url, merge_signals, normalize_signal


def test_canonical_url_drops_tracking_and_keeps_meaningful_query():
    url = "HTTPS://www.Forum.example/t/1/?utm_source=x&page=2&ref=abc#top"
    assert canonical_url(url) == "https://forum.example/t/1?page=2"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "forum.example/t", "", "ftp://a.example/x"])
def test_rejects_unsafe_or_incomplete_url(make_signal, url):
    with pytest.raises(SignalError):
        normalize_signal(make_signal(url=url))


@pytest.mark.parametrize("field", ["source", "checked_at", "evidence_class", "signal_type", "summary", "relevance"])
def test_required_fields(make_signal, field):
    with pytest.raises(SignalError, match=field):
        normalize_signal(make_signal(**{field: ""}))


def test_published_at_must_be_stated_even_when_unknown(make_signal):
    raw = {k: v for k, v in make_signal().items() if k != "published_at"}
    with pytest.raises(SignalError, match="published_at"):
        normalize_signal(raw)
    assert normalize_signal({**raw, "published_at": None})["published_at"] is None


@pytest.mark.parametrize("value", ["10.01.2030", "2030-13-01"])
def test_rejects_bad_dates(make_signal, value):
    with pytest.raises(SignalError):
        normalize_signal(make_signal(checked_at=value))


def test_rejects_unknown_enum(make_signal):
    with pytest.raises(SignalError, match="evidence_class"):
        normalize_signal(make_signal(evidence_class="rumour"))


def test_author_is_pseudonymised_and_input_not_mutated(make_signal):
    raw = make_signal(author="Real Name")
    result = normalize_signal(raw)
    assert "author" not in result
    assert "Real Name" not in str(result)
    assert raw["author"] == "Real Name"
    again = normalize_signal(make_signal(author="real name ", native_id="2"))
    assert again["author_key"] == result["author_key"]


def test_own_material_is_never_a_signal(make_signal):
    raw = make_signal(url="https://blog.ours.example/post")
    with pytest.raises(SignalError, match="own_domains"):
        normalize_signal(raw, own_domains=["ours.example"])
    assert normalize_signal(make_signal(url="https://notours.example/x"), own_domains=["ours.example"])


def test_internal_signal_needs_ref_not_url(make_signal):
    raw = {k: v for k, v in make_signal(source="internal").items() if k != "url"}
    with pytest.raises(SignalError, match="ref"):
        normalize_signal(raw)
    assert normalize_signal({**raw, "ref": "ticket-17"})["ref"] == "ticket-17"


def test_vendor_case_needs_buyer(make_signal):
    with pytest.raises(SignalError, match="buyer"):
        normalize_signal(make_signal(evidence_class="vendor_case"))


def test_merge_skips_duplicates(make_signal):
    one = normalize_signal(make_signal())
    same = normalize_signal(make_signal(url="https://www.forum.example/t/1?utm_medium=z"))
    merged, summary = merge_signals([one], [same])
    assert len(merged) == 1
    assert summary == {"added": [], "updated": [], "unchanged": [one["signal_id"]]}


def test_merge_updates_status_and_keeps_history(make_signal):
    old = normalize_signal(make_signal(status="open"))
    new = normalize_signal(make_signal(status="fixed", checked_at="2030-02-10"))
    merged, summary = merge_signals([old], [new])
    assert merged[0]["status"] == "fixed"
    assert merged[0]["checked_at"] == "2030-02-10"
    assert merged[0]["history"][0]["status"] == "open"
    assert summary["updated"] == [old["signal_id"]]
    assert old["status"] == "open" and "history" not in old


def test_older_check_does_not_overwrite_newer(make_signal):
    new = normalize_signal(make_signal(status="fixed", checked_at="2030-02-10"))
    old = normalize_signal(make_signal(status="open", checked_at="2030-01-10"))
    merged, _ = merge_signals([new], [old])
    assert merged[0]["status"] == "fixed"


def test_two_authors_on_one_page_are_two_signals(make_signal):
    a = normalize_signal(make_signal(native_id=None, author="a"))
    b = normalize_signal(make_signal(native_id=None, author="b"))
    assert a["signal_id"] != b["signal_id"]


def test_recheck_without_status_keeps_known_status(make_signal):
    old = normalize_signal(make_signal(status="fixed", status_url="https://a.example/fix"))
    new = normalize_signal(make_signal(checked_at="2030-02-10"))
    merged, summary = merge_signals([old], [new])
    assert merged[0]["status"] == "fixed" and merged[0]["checked_at"] == "2030-02-10"
    assert summary["updated"] == []


def test_new_signal_gets_unknown_status(make_signal):
    merged, _ = merge_signals([], [normalize_signal(make_signal())])
    assert merged[0]["status"] == "unknown"


def test_reopened_problem_drops_stale_status_url(make_signal):
    old = normalize_signal(make_signal(status="fixed", status_url="https://a.example/fix"))
    new = normalize_signal(make_signal(status="open", checked_at="2030-02-10"))
    assert merge_signals([old], [new])[0][0]["status_url"] is None


@pytest.mark.parametrize("own", ["https://mine.example", "mine.example/", "WWW.mine.example", "mine.example/blog"])
def test_own_domains_accept_any_spelling(make_signal, own):
    with pytest.raises(SignalError, match="own_domains"):
        normalize_signal(make_signal(url="https://blog.mine.example/p"), own_domains=[own])


@pytest.mark.parametrize("own", ["mine.example", [None], [""], [5]])
def test_malformed_own_domains_fail_closed(make_signal, own):
    with pytest.raises(SignalError, match="own_domains"):
        normalize_signal(make_signal(), own_domains=own)


@pytest.mark.parametrize("changes", [
    {"status": []}, {"evidence_class": []}, {"themes": 5}, {"themes": "экспорт"}, {"themes": [1]}, {"url": 5}])
def test_wrong_types_are_clean_errors(make_signal, changes):
    with pytest.raises(SignalError):
        normalize_signal(make_signal(**changes))
