"""Повторная сверка наблюдений с источником: голоса за и против идей, видимые в отчёте сразу."""
from __future__ import annotations

import rules
from scoring import is_wrong, same_side

VOICE_ORDER = {"payment": 0, "behavior": 1, "voice": 2, "vendor_case": 3, "market_fact": 4, "commentary": 5}
RELEVANCE_ORDER = {"high": 0, "medium": 1, "low": 2}


class VerifyError(ValueError):
    """Итог сверки записан некорректно."""


def result_of(signal):
    mark = signal.get("verification")
    return mark.get("result") if isinstance(mark, dict) else None


def strongest_first(signals):
    """Сначала целевой сегмент, внутри него дела важнее слов, потом свежие. Ошибочные записи не нужны."""
    recent = sorted((s for s in signals if not is_wrong(s)), key=lambda s: s.get("published_at") or "", reverse=True)
    return sorted(recent, key=lambda s: (RELEVANCE_ORDER[s["relevance"]], VOICE_ORDER[s["evidence_class"]]))


def _shown(card, by_id):
    """Голоса карточки, которые владелец прочитает первыми, в том же порядке и группах, что и в отчёте."""
    ours = same_side([by_id[i] for i in card.get("signal_ids", []) if i in by_id], card.get("segment_key"))
    customers = [s for s in ours if s["evidence_class"] in rules.FIRST_PARTY]
    market = [s for s in ours if s["evidence_class"] not in rules.FIRST_PARTY]
    against = [by_id[i] for i in card.get("counter_signal_ids", []) if i in by_id]
    return [s for group in (customers, market, against) for s in strongest_first(group)[:rules.SHOWN_VOICES]]


def pending(data):
    """Что ещё не сверено. Выводы исследователя сюда не попадают: проверяющий не должен их знать."""
    by_id = {s["signal_id"]: s for s in data["signals"]}
    cards = [c for c in data["opportunities"] if c.get("decision") in rules.ACTIVE_DECISIONS]
    uses = [(s["signal_id"], c["opportunity_id"]) for c in cards for s in _shown(c, by_id) if result_of(s) not in rules.VERIFY_RESULTS]
    fields = ("signal_id", "source", "url", "ref", "native_id", "published_at", "evidence_class", "summary", "quote")
    return [{**{f: by_id[i][f] for f in fields if by_id[i].get(f)}, "opportunities": [o for s, o in uses if s == i]}
            for i in dict.fromkeys(s for s, _ in uses)]


def _checked(raw, known):
    if not isinstance(raw.get("signal_id"), str) or raw["signal_id"] not in known:
        raise VerifyError("signal_id: нет наблюдения %r" % (raw.get("signal_id"),))
    if not isinstance(raw.get("result"), str) or raw["result"] not in rules.VERIFY_RESULTS:
        raise VerifyError("result: %r, допустимо %s" % (raw.get("result"), ", ".join(rules.VERIFY_RESULTS)))
    note = raw["note"].strip() if isinstance(raw.get("note"), str) else ""
    if raw["result"] != "confirmed" and not note:
        raise VerifyError("note: для %s объясните, что увидели в источнике" % raw["result"])
    return raw["signal_id"], {"result": raw["result"], "note": note}


def apply(signals, results, day):
    """Вернуть новую базу с отметками. Если хоть одна запись неверна, не меняется ничего."""
    known = {s["signal_id"] for s in signals}
    marks = dict(_checked(r, known) for r in results)
    return [{**s, "verification": {**marks[s["signal_id"]], "checked_at": day}} if s["signal_id"] in marks else s
            for s in signals]
