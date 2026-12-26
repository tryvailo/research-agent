"""Оценка возможностей: уверенность и потолки выводятся из доказательств."""
from __future__ import annotations

import rules

ORDER = {"fix": -1, "validated": 0, "qualified": 1, "adjacent": 2, "hypothesis": 3, "rejected": 4}


class ScoringError(ValueError):
    """Карточка возможности заполнена некорректно."""


def is_wrong(signal):
    """Источник говорит не то, что записано: такое наблюдение не считается нигде."""
    mark = signal.get("verification")
    return isinstance(mark, dict) and mark.get("result") == "wrong"


def independent_sources(signals, classes=rules.DEMAND_CLASSES):
    """Группы записей от независимых источников спроса.

    Записи с общим автором или общей компанией попадают в одну группу.
    Все анонимные вместе считаются одним источником.
    """
    groups = []
    for signal in signals:
        if signal["relevance"] == "low" or signal["evidence_class"] not in classes or is_wrong(signal):
            continue
        keys = _identities(signal)
        joined = [g for g in groups if g & keys]
        groups = [g for g in groups if not g & keys] + [frozenset(keys.union(*joined))]
    return groups


def _identities(signal):
    buyer = str(signal.get("buyer") or "").strip().lower()
    named = {"buyer:" + buyer} if buyer and buyer != "anonymous" else set()
    # Автор кейса - поставщик, а не клиент: независимость определяет только покупатель.
    is_vendor_story = signal["evidence_class"] == "vendor_case"
    author = {signal["author_key"]} if signal.get("author_key") and not is_vendor_story else set()
    return frozenset(named | author) or frozenset({"anonymous"})


def validate_factors(mode, factors):
    if not isinstance(mode, str) or mode not in rules.MODES:
        raise ScoringError("mode: %r, допустимо %s" % (mode, ", ".join(rules.MODES)))
    if not isinstance(factors, dict):
        raise ScoringError("factors: нужен объект с оценками")
    for name in rules.MODES[mode]:
        value = factors.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
            raise ScoringError("factors.%s: нужно целое число от 1 до 5" % name)


def resolve(signal_ids, signals):
    by_id = {s["signal_id"]: s for s in signals}
    missing = [str(i) for i in signal_ids if not isinstance(i, str) or i not in by_id]
    if missing:
        raise ScoringError("неизвестные signal_ids: %s" % ", ".join(missing))
    return [by_id[i] for i in signal_ids]


def _apply_caps(mode, factors, evidence):
    capped, notes = dict(factors), []
    for name, (classes, needed) in rules.CAPS[mode].items():
        found = len(independent_sources(evidence, classes))
        if factors[name] > rules.CAP_VALUE and found < needed:
            capped = {**capped, name: rules.CAP_VALUE}
            notes = notes + ["%s: %d → %d, независимых источников %d из %d (%s)" % (
                name, factors[name], rules.CAP_VALUE, found, needed, ", ".join(sorted(classes)))]
    return capped, notes


def _latest_result(opportunity_id, experiments):
    results = [e for e in experiments
               if e["opportunity_id"] == opportunity_id and e["result"] != "inconclusive"]
    return max(reversed(results), key=lambda e: e["date"])["result"] if results else None


def same_side(evidence, key):
    """Покупатели не доказывают спрос продавцов: голос другого сегмента не считается."""
    return [s for s in evidence if not key or s.get("segment_key") in (None, "", key)]


def _target_only(evidence, key):
    """Только люди из целевого сегмента, без похожих рынков."""
    return [s for s in evidence if s["relevance"] == "high" and (not key or s.get("segment_key") == key)]


def _enough(mode, evidence):
    customers = len(independent_sources(evidence, rules.FIRST_PARTY))
    if mode == "features":
        return customers >= rules.MIN_INDEPENDENT
    if mode == "segments":
        return customers >= 1 and len(independent_sources(evidence)) >= rules.MIN_INDEPENDENT
    return len(independent_sources(evidence, rules.BUYER_CLASSES)) >= rules.MIN_INDEPENDENT


def _status(mode, evidence, target):
    if _enough(mode, target):
        return "qualified"
    return "adjacent" if _enough(mode, evidence) else "hypothesis"


def _confidence(customers, target):
    if target >= rules.MIN_INDEPENDENT:
        return rules.CONFIDENCE_MEDIUM
    return rules.CONFIDENCE_ADJACENT if customers >= rules.MIN_INDEPENDENT else rules.CONFIDENCE_LOW


def _raw_score(mode, factors):
    if mode == "features":
        return factors["frequency"] * factors["impact"] * factors["strategic_fit"] / factors["effort"]
    names = rules.MODES[mode]
    return 100 * sum(factors[n] for n in names) / (5 * len(names))


def evaluate(opportunity, signals, experiments):
    """Вернуть новую карточку с итоговой оценкой, статусом и пояснениями."""
    linked = resolve(opportunity.get("signal_ids", []), signals)
    if is_fix(opportunity):
        return _fix(opportunity)
    mode, key = opportunity.get("mode"), opportunity.get("segment_key")
    validate_factors(mode, opportunity.get("factors"))
    evidence = same_side(linked, key)
    target_evidence = _target_only(evidence, key)
    factors, caps = _apply_caps(mode, opportunity["factors"], evidence)
    customers = len(independent_sources(evidence, rules.FIRST_PARTY))
    target = len(independent_sources(target_evidence, rules.FIRST_PARTY))
    result = _latest_result(opportunity["opportunity_id"], experiments)
    confidence, status = _confidence(customers, target), _status(mode, evidence, target_evidence)
    if result == "confirmed":
        confidence, status = rules.CONFIDENCE_HIGH, "validated"
    score = 0 if result == "rejected" else round(_raw_score(mode, factors) * confidence, 1)
    return {
        **opportunity,
        "factors": factors,
        "caps": caps,
        "confidence": confidence,
        "status": "rejected" if result == "rejected" else status,
        "score": score,
        "independent_customers": customers,
        "target_customers": target,
        "independent_sources": len(independent_sources(evidence)),
    }


def is_fix(item):
    return item.get("decision") == rules.FIX


def _fix(item):
    return {**item, "mode": "features", "factors": {}, "caps": [], "confidence": None, "status": "fix", "score": None,
            "independent_customers": 0, "target_customers": 0, "independent_sources": 0}


def is_message(item):
    """Рассказать о готовом почти ничего не стоит, поэтому такие идеи не сравниваются с работой."""
    return item.get("decision") == "Position"


def rank(opportunities, signals, experiments):
    """Подтверждённые выше гипотез; внутри группы по баллу. Режимы не смешиваются."""
    results = [evaluate(o, signals, experiments) for o in opportunities]
    return sorted(results, key=lambda r: (r["mode"], ORDER[r["status"]], is_message(r), -(r["score"] or 0)))
