import pytest

import records
import report
from signals import normalize_signal

CLAIM = {"claim": "56% записались", "by": "поставщик", "denominator": "от тех, до кого дозвонились",
         "baseline": "не раскрыто", "period": "не раскрыто", "control": "не раскрыто"}
TRANSFER = {"source": "https://vendor.example/case", "claims": [CLAIM], "principle": "Малый поток и проверка человеком",
            "differences": "Там звонит компания, у нас звонит клиент", "economics": "150 обращений: затраты 112, цена 199",
            "boundaries": "Цену и наличие подтверждает человек", "gates": "2 из 10 готовы платить; 100% срочных передано"}


def data(card):
    return {"profile": {"segment": "a", "job": "b", "market": "c"}, "signals": [], "opportunities": [card],
            "experiments": [], "coverage": []}


def test_complete_transfer_passes(make_opportunity):
    assert records.problems(data(make_opportunity(transfer=TRANSFER))) == []


def test_card_without_foreign_case_needs_no_transfer(make_opportunity):
    assert records.problems(data(make_opportunity())) == []


@pytest.mark.parametrize("field", ["source", "principle", "differences", "economics", "boundaries", "gates"])
def test_missing_part_of_transfer_is_named(make_opportunity, field):
    found = records.problems(data(make_opportunity(transfer={**TRANSFER, field: " "})))
    assert any("transfer." + field in p for p in found)


@pytest.mark.parametrize("field", ["claim", "by", "denominator", "baseline", "period", "control"])
def test_number_without_denominator_or_baseline_is_named(make_opportunity, field):
    claim = {k: v for k, v in CLAIM.items() if k != field}
    found = records.problems(data(make_opportunity(transfer={**TRANSFER, "claims": [CLAIM, claim]})))
    assert any("transfer.claims[2]." + field in p for p in found)


@pytest.mark.parametrize("value", ["кейс", [], {**TRANSFER, "claims": []}, {**TRANSFER, "claims": "56%"},
                                   {**TRANSFER, "claims": ["56%"]}])
def test_wrong_shape_is_explained(make_opportunity, value):
    assert any("transfer" in p for p in records.problems(data(make_opportunity(transfer=value))))


def test_report_shows_what_the_number_is_measured_from(make_opportunity):
    evil = {**CLAIM, "claim": "<b>99%</b>"}
    html = report.render(data(make_opportunity(transfer={**TRANSFER, "claims": [CLAIM, evil]})), "2030-01-10")
    assert "от тех, до кого дозвонились" in html and "Там звонит компания" in html
    assert "<b>99%</b>" not in html and '<a href="https://vendor.example/case">' in html


def test_empty_value_is_not_printed_as_none(make_opportunity):
    html = report.render(data(make_opportunity(transfer={**TRANSFER, "claims": [{**CLAIM, "baseline": None}]})), "2030-01-10")
    assert "None" not in html


def test_report_survives_unfinished_transfer(make_opportunity):
    for value in ("кейс", {"claims": "56%"}, {"claims": [1]}):
        assert "Надёжный экспорт" in report.render(data(make_opportunity(transfer=value)), "2030-01-10")


def test_vendor_story_is_not_shown_as_customer_voice(make_signal, make_opportunity):
    story = normalize_signal(make_signal(evidence_class="vendor_case", buyer="Firm", author=None, summary="Рассказ поставщика"))
    base = {**data(make_opportunity(signal_ids=[story["signal_id"]])), "signals": [story]}
    html = report.render(base, "2030-01-10")
    assert "Голосов клиентов не найдено" in html and "Что говорят люди" not in html
    assert html.index("Что говорит рынок") < html.index("Рассказ поставщика")
