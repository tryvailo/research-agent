"""Проверка карточек возможностей, экспериментов и охвата."""
from __future__ import annotations

import rivals
import rules
import scoring
import verify
from signals import check_date


class RecordError(ValueError):
    """Запись не соответствует схеме."""


def _require(raw, fields):
    for field in fields:
        if not isinstance(raw.get(field), str) or not raw[field].strip():
            raise RecordError("%s: обязательное поле" % field)


def _choice(raw, field, allowed):
    if not isinstance(raw.get(field), str) or raw[field] not in allowed:
        raise RecordError("%s: %r, допустимо %s" % (field, raw.get(field), ", ".join(sorted(allowed))))


def segment_problems(profile):
    """Ошибки списка сегментов. Он нужен, когда у продукта несколько разных сторон."""
    segments = profile.get("segments") or []
    if not isinstance(segments, list) or not all(isinstance(s, dict) for s in segments):
        return ["profile.segments: нужен список объектов key, name, job"]
    broken = [s for s in segments
              if not all(isinstance(s.get(f), str) and s[f].strip() for f in ("key", "name", "job"))]
    keys = [s.get("key") for s in segments if s not in broken]
    found = ["profile.segments: у каждого сегмента заполните key, name, job"] if broken else []
    return found + (["profile.segments: key повторяется"] if len(set(keys)) < len(keys) else [])


def check_segment(raw, profile):
    """Вернуть запись, если её сегмент описан в профиле."""
    key = raw.get("segment_key") if isinstance(raw, dict) else None
    if not key:
        return raw
    wrong = segment_problems(profile)
    known = [] if wrong else [s["key"] for s in profile.get("segments") or []]
    if key not in known:
        raise RecordError("segment_key: %r нет в profile.segments (%s)" % (key, ", ".join(known) or "список пуст"))
    return raw


def opportunity(raw, data):
    _choice(raw, "decision", rules.DECISIONS)
    fields = ("proof", "solution") if scoring.is_fix(raw) else ("segment", "job")
    _require(raw, ("opportunity_id", "title", "problem") + fields)
    check_segment(raw, data["profile"])
    if raw.get("review_on"):
        check_date(raw["review_on"], "review_on")
    for field in ("signal_ids", "counter_signal_ids"):
        if not isinstance(raw.get(field, []), list):
            raise RecordError("%s: нужен список" % field)
    scoring.resolve(raw.get("counter_signal_ids", []), data["signals"])
    scoring.evaluate(raw, data["signals"], [])
    # У исправления режима нет, но база хранит его у каждой карточки.
    return {**raw, "mode": "features"} if scoring.is_fix(raw) else dict(raw)


def experiment(raw, data):
    _require(raw, ("experiment_id", "opportunity_id", "metric", "learned"))
    _choice(raw, "result", rules.EXPERIMENT_RESULTS)
    check_date(raw.get("date"), "date")
    if raw["opportunity_id"] not in {o["opportunity_id"] for o in data["opportunities"]}:
        raise RecordError("opportunity_id: нет карточки %s" % raw["opportunity_id"])
    return dict(raw)


def coverage(raw, _data):
    _require(raw, ("source", "pass"))
    _choice(raw, "status", rules.COVERAGE_STATUSES)
    for field in ("period_from", "period_to", "checked_at"):
        check_date(raw.get(field), field)
    if isinstance(raw.get("found"), bool) or not isinstance(raw.get("found"), int) or raw["found"] < 0:
        raise RecordError("found: нужно число найденных наблюдений")
    if raw["status"] != "ok" and not raw.get("note"):
        raise RecordError("note: объясните неполный охват")
    return {**raw, "source": raw["source"].strip().lower(), "pass": raw["pass"].strip()}


def upsert(existing, incoming, key):
    merged = {**{r[key]: r for r in existing}, **{r[key]: r for r in incoming}}
    return list(merged.values())


def _covered_to(rows):
    """Конец непрерывного охвата от первого успешного прохода. Пропуск его останавливает."""
    end = None
    for row in sorted((r for r in rows if r["status"] == "ok"), key=lambda r: r["period_from"]):
        if end is not None and row["period_from"] > end:
            break
        end = max(end or row["period_to"], row["period_to"])
    return end


def watermarks(rows):
    """До какой даты каждый источник проверен без пропусков."""
    groups = {}
    for row in sorted(rows, key=lambda r: r["checked_at"]):
        name = (row["source"], row["pass"])
        groups = {**groups, name: groups.get(name, []) + [row]}
    return [{"source": source, "pass": search_pass, "covered_to": _covered_to(items),
             "last_status": items[-1]["status"]} for (source, search_pass), items in groups.items()]


def _unexplained(item):
    """Оценки, которые тянут балл вверх, но ничем не обоснованы."""
    notes = item.get("factor_notes")
    notes = notes if isinstance(notes, dict) else {}
    strong = [f for f in rules.MODES[item["mode"]]
              if (item["factors"][f] <= 2 if f == "effort" else item["factors"][f] >= 4)]
    return ["factor_notes." + f for f in strong if not notes.get(f)]


def _filled(source, field):
    return isinstance(source.get(field), str) and bool(source[field].strip())


def _transfer_gaps(transfer):
    """Чего не хватает в разборе чужого кейса. Нераскрытое пишут словами «не раскрыто»."""
    if transfer is None:
        return []
    if not isinstance(transfer, dict):
        return ["transfer: объект с разбором кейса"]
    gaps = ["transfer." + f for f in rules.TRANSFER_FIELDS if not _filled(transfer, f)]
    claims = transfer.get("claims")
    if not isinstance(claims, list) or not claims or not all(isinstance(c, dict) for c in claims):
        return gaps + ["transfer.claims: список цифр кейса"]
    return gaps + ["transfer.claims[%d].%s" % (number, f) for number, claim in enumerate(claims, 1)
                   for f in rules.CLAIM_FIELDS if not _filled(claim, f)]


def _card_gaps(item, status, against):
    test = item.get("experiment")
    test = test if isinstance(test, dict) else {}
    gaps = [f for f in ("critique", "review_on") if not item.get(f)]
    gaps = gaps + ["experiment." + f for f in ("metric", "success", "stop") if not test.get(f)]
    gaps = gaps + _unexplained(item) + _transfer_gaps(item.get("transfer"))
    if not against and not item.get("counter_search"):
        gaps = gaps + ["counter_signal_ids или counter_search (что искал против идеи)"]
    if item["decision"] == "Build" and status != "validated":
        gaps = gaps + ["подтверждённый эксперимент для решения Build, до него ставьте Test"]
    return gaps


def _reason(checking, *args):
    try:
        checking(*args)
    except ValueError as error:
        return str(error)
    return None


def _check_stored_signal(signal, profile):
    for field, allowed in (("evidence_class", rules.EVIDENCE_CLASSES), ("relevance", rules.RELEVANCE)):
        _choice(signal, field, allowed)
    check_segment(signal, profile)


def damaged(data):
    """Записи, испорченные ручной правкой: по ним нельзя ни считать, ни строить отчёт."""
    signals = [(s["signal_id"], _reason(_check_stored_signal, s, data["profile"])) for s in data["signals"]]
    cards = [(o["opportunity_id"], _reason(opportunity, o, data)) for o in data["opportunities"]]
    return ["%s: %s" % (name, reason) for name, reason in signals + cards if reason]


def _unfinished(data):
    steps = sum(1 for line in data.get("plan", "").splitlines() if line.lstrip().startswith("- [ ]"))
    unverified = len(verify.pending(data))
    return (["plan.md: не закрыто шагов: %d" % steps] if steps else []) + (
        ["сверка с источником: осталось %d наблюдений, смотри research.py verify" % unverified] if unverified else [])


def problems(data):
    """Чего не хватает, чтобы опираться на исследование."""
    broken = damaged(data)
    if broken:
        return segment_problems(data["profile"]) + rivals.list_problems(data["profile"]) + broken
    segments = data["profile"].get("segments")
    needed = ("market",) if segments else ("segment", "job", "market")
    found = ["profile.%s: не заполнено" % f for f in needed if not data["profile"].get(f)]
    found = found + segment_problems(data["profile"]) + rivals.problems(data)
    unassigned = [s for s in data["signals"] if s["relevance"] == "high" and not s.get("segment_key")]
    if segments and unassigned:
        found = found + ["signals: %d наблюдений целевого сегмента без segment_key" % len(unassigned)]
    if data["signals"] and not data["coverage"]:
        found = found + ["coverage: не записан охват источников"]
    for item in (o for o in data["opportunities"] if not scoring.is_fix(o)):
        if segments and not item.get("segment_key"):
            found = found + ["%s: нужно заполнить segment_key" % item["opportunity_id"]]
        status = scoring.evaluate(item, data["signals"], data["experiments"])["status"]
        against = [s for s in scoring.resolve(item.get("counter_signal_ids", []), data["signals"]) if not scoring.is_wrong(s)]
        found = found + ["%s: нужно заполнить %s" % (item["opportunity_id"], g) for g in _card_gaps(item, status, against)]
    return found + _unfinished(data)
