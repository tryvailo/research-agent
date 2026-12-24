import pytest

from scoring import ScoringError, evaluate, independent_sources, rank
from signals import normalize_signal


@pytest.fixture
def signals(make_signal):
    def build(count, **changes):
        return [normalize_signal(make_signal(native_id=str(i), author="u%d" % i, **changes)) for i in range(count)]

    return build


def ids(items):
    return [s["signal_id"] for s in items]


def test_same_author_counts_once(make_signal):
    same = [normalize_signal(make_signal(native_id=str(i))) for i in range(5)]
    assert len(independent_sources(same)) == 1


def test_anonymous_signals_count_as_one_at_most(make_signal):
    anon = [normalize_signal(make_signal(native_id=str(i), author=None)) for i in range(4)]
    assert len(independent_sources(anon)) == 1


def test_low_relevance_is_ignored(signals):
    assert len(independent_sources(signals(3, relevance="low"))) == 0


def test_single_signal_stays_hypothesis(signals, make_opportunity):
    s = signals(1)
    result = evaluate(make_opportunity(signal_ids=ids(s)), s, [])
    assert result["confidence"] == 0.5
    assert result["status"] == "hypothesis"


def test_two_independent_customers_qualify(signals, make_opportunity):
    s = signals(2)
    result = evaluate(make_opportunity(signal_ids=ids(s)), s, [])
    assert result["status"] == "qualified"
    assert result["confidence"] == 0.8
    assert result["score"] == pytest.approx(2 * 3 * 4 * 0.8 / 2)


def test_vendor_cases_do_not_qualify_features_but_do_qualify_niches(make_signal, make_opportunity):
    cases = [
        normalize_signal(make_signal(native_id=b, author=None, evidence_class="vendor_case", buyer=b))
        for b in ("Buyer A", "Buyer B")
    ]
    feature = evaluate(make_opportunity(signal_ids=ids(cases)), cases, [])
    assert feature["status"] == "hypothesis"
    factors = dict(repeatability=3, economic_value=3, buyer_access=3, common_core=3, differentiation=3, delivery_ease=3)
    niche = evaluate(make_opportunity(mode="niches", factors=factors, signal_ids=ids(cases)), cases, [])
    assert niche["status"] == "qualified"
    assert niche["confidence"] == 0.5


def test_market_facts_and_opinions_are_not_demand(make_signal, make_opportunity):
    s = [normalize_signal(make_signal())] + [
        normalize_signal(make_signal(native_id=c, author=c, evidence_class=c)) for c in ("market_fact", "commentary")]
    factors = dict(pain=3, product_fit=3, willingness_to_pay=3, channel_access=3, differentiation=3, scaling_ease=3)
    result = evaluate(make_opportunity(mode="segments", factors=factors, signal_ids=ids(s)), s, [])
    assert result["status"] == "hypothesis"
    assert result["independent_sources"] == 1


def test_unsupported_high_ratings_are_capped_and_explained(signals, make_opportunity):
    s = signals(2)
    factors = dict(pain=5, product_fit=4, willingness_to_pay=5, channel_access=4, differentiation=4, scaling_ease=4)
    result = evaluate(make_opportunity(mode="segments", factors=factors, signal_ids=ids(s)), s, [])
    assert result["factors"]["pain"] == 3
    assert result["factors"]["willingness_to_pay"] == 3
    assert len(result["caps"]) == 2


def test_payment_evidence_lifts_the_cap(make_signal, make_opportunity):
    s = [
        normalize_signal(make_signal(native_id=str(i), author="u%d" % i, evidence_class="payment"))
        for i in range(3)
    ]
    factors = dict(pain=5, product_fit=4, willingness_to_pay=5, channel_access=4, differentiation=4, scaling_ease=4)
    result = evaluate(make_opportunity(mode="segments", factors=factors, signal_ids=ids(s)), s, [])
    assert result["caps"] == []


def test_confirmed_experiment_raises_confidence(signals, make_opportunity):
    s = signals(2)
    exp = [{"experiment_id": "e1", "opportunity_id": "o1", "result": "confirmed", "date": "2030-02-01"}]
    result = evaluate(make_opportunity(signal_ids=ids(s)), s, exp)
    assert result["confidence"] == 1.0
    assert result["status"] == "validated"


def test_latest_experiment_wins(signals, make_opportunity):
    s = signals(2)
    exp = [
        {"experiment_id": "e2", "opportunity_id": "o1", "result": "rejected", "date": "2030-03-01"},
        {"experiment_id": "e1", "opportunity_id": "o1", "result": "confirmed", "date": "2030-02-01"},
    ]
    result = evaluate(make_opportunity(signal_ids=ids(s)), s, exp)
    assert result["status"] == "rejected"
    assert result["score"] == 0


def test_inconclusive_experiment_changes_nothing(signals, make_opportunity):
    s = signals(2)
    exp = [{"experiment_id": "e1", "opportunity_id": "o1", "result": "inconclusive", "date": "2030-02-01"}]
    assert evaluate(make_opportunity(signal_ids=ids(s)), s, exp)["status"] == "qualified"


@pytest.mark.parametrize("factors", [
    {"frequency": 2}, {"frequency": 0, "impact": 3, "strategic_fit": 4, "effort": 2},
    {"frequency": 6, "impact": 3, "strategic_fit": 4, "effort": 2},
    {"frequency": True, "impact": 3, "strategic_fit": 4, "effort": 2},
])
def test_invalid_factors(make_opportunity, factors):
    with pytest.raises(ScoringError):
        evaluate(make_opportunity(factors=factors), [], [])


def test_unknown_signal_reference(make_opportunity):
    with pytest.raises(ScoringError, match="s_missing"):
        evaluate(make_opportunity(signal_ids=["s_missing"]), [], [])


def test_rank_puts_hypotheses_below_qualified(signals, make_opportunity):
    s = signals(2)
    strong_words = make_opportunity(
        opportunity_id="loud", signal_ids=ids(s)[:1],
        factors={"frequency": 3, "impact": 3, "strategic_fit": 5, "effort": 1})
    modest = make_opportunity(opportunity_id="proven", signal_ids=ids(s))
    ranked = rank([strong_words, modest], s, [])
    assert [r["opportunity_id"] for r in ranked] == ["proven", "loud"]


def test_same_author_with_and_without_buyer_is_one(make_signal):
    s = [normalize_signal(make_signal(native_id="1")), normalize_signal(make_signal(native_id="2", buyer="Acme"))]
    assert len(independent_sources(s)) == 1


def test_anonymous_buyers_count_once_even_from_different_vendors(make_signal):
    s = [normalize_signal(make_signal(native_id=a, author=a, evidence_class="vendor_case", buyer="Anonymous"))
         for a in ("agency-a", "agency-b", "agency-c")]
    assert len(independent_sources(s)) == 1


def test_one_vendor_can_describe_two_independent_buyers(make_signal):
    s = [normalize_signal(make_signal(native_id=b, author="agency", evidence_class="vendor_case", buyer=b))
         for b in ("A", "B")]
    assert len(independent_sources(s)) == 2


def test_same_day_experiments_use_last_recorded(signals, make_opportunity):
    s = signals(2)
    exp = [{"experiment_id": e, "opportunity_id": "o1", "result": r, "date": "2030-02-01"}
           for e, r in (("e1", "confirmed"), ("e2", "rejected"))]
    assert evaluate(make_opportunity(signal_ids=ids(s)), s, exp)["status"] == "rejected"


@pytest.mark.parametrize("changes", [{"mode": []}, {"signal_ids": [["x"]]}, {"signal_ids": [None]}])
def test_wrong_types_are_clean_errors(make_opportunity, changes):
    with pytest.raises(ScoringError):
        evaluate(make_opportunity(**changes), [], [])


def test_messages_do_not_outrank_product_work(signals, make_opportunity):
    s = signals(2)
    message = make_opportunity(opportunity_id="say", decision="Position", signal_ids=ids(s),
                               factors={"frequency": 3, "impact": 3, "strategic_fit": 5, "effort": 1})
    work = make_opportunity(opportunity_id="do", signal_ids=ids(s))
    assert [r["opportunity_id"] for r in rank([message, work], s, [])] == ["do", "say"]


def test_neighbouring_market_is_not_the_target_segment(signals, make_opportunity):
    s = signals(6, relevance="medium")
    result = evaluate(make_opportunity(signal_ids=ids(s)), s, [])
    assert result["status"] == "adjacent" and result["confidence"] == 0.65
    assert result["independent_customers"] == 6 and result["target_customers"] == 0


def test_two_target_customers_among_many_qualify(make_signal, make_opportunity):
    s = [normalize_signal(make_signal(native_id=str(i), author="u%d" % i, relevance="high" if i < 2 else "medium"))
         for i in range(5)]
    result = evaluate(make_opportunity(signal_ids=ids(s)), s, [])
    assert result["status"] == "qualified" and result["target_customers"] == 2


def test_segment_needs_its_own_voice(signals, make_opportunity):
    s = signals(4, relevance="medium")
    factors = dict(pain=3, product_fit=3, willingness_to_pay=3, channel_access=3, differentiation=3, scaling_ease=3)
    assert evaluate(make_opportunity(mode="segments", factors=factors, signal_ids=ids(s)), s, [])["status"] == "adjacent"
