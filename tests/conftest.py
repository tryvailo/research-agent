import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "product-research" / "scripts"
sys.path.insert(0, str(SCRIPTS))


@pytest.fixture
def make_signal():
    def build(**changes):
        base = {
            "source": "forum",
            "url": "https://forum.example/t/1",
            "native_id": "1",
            "author": "user-one",
            "checked_at": "2030-01-10",
            "published_at": "2030-01-01",
            "evidence_class": "voice",
            "signal_type": "complaint",
            "relevance": "high",
            "summary": "Экспорт теряет строки",
        }
        return {**base, **changes}

    return build


@pytest.fixture
def make_opportunity():
    def build(**changes):
        base = {
            "opportunity_id": "o1",
            "mode": "features",
            "title": "Надёжный экспорт",
            "segment": "Бухгалтер небольшой фирмы",
            "job": "Сдать отчёт без ручной сверки",
            "problem": "Экспорт теряет строки",
            "signal_ids": [],
            "factors": {"frequency": 2, "impact": 3, "strategic_fit": 4, "effort": 2},
            "critique": "Возможно, проблема уже исправлена",
            "counter_search": "Искал довольных пользователей экспорта, не нашёл",
            "factor_notes": {"strategic_fit": "Экспорт входит в главный сценарий", "effort": "Меняется один модуль"},
            "experiment": {"metric": "доля верных строк", "success": "100%", "stop": "<95%"},
            "decision": "Test",
            "review_on": "2030-02-01",
        }
        return {**base, **changes}

    return build
