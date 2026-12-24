"""Проверка карточек возможностей, экспериментов и охвата."""
from __future__ import annotations

import rules
import scoring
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


def opportunity(raw, data):
    _require(raw, ("opportunity_id", "title", "segment", "job", "problem"))
    _choice(raw, "decision", rules.DECISIONS)
    if raw.get("review_on"):
        check_date(raw["review_on"], "review_on")
    for field in ("signal_ids", "counter_signal_ids"):
        if not isinstance(raw.get(field, []), list):
            raise RecordError("%s: нужен список" % field)
    scoring.resolve(raw.get("counter_signal_ids", []), data["signals"])
    scoring.evaluate(raw, data["signals"], [])
    return dict(raw)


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


def _card_gaps(item, status):
    test = item.get("experiment")
    test = test if isinstance(test, dict) else {}
    gaps = [f for f in ("critique", "review_on") if not item.get(f)]
    gaps = gaps + ["experiment." + f for f in ("metric", "success", "stop") if not test.get(f)]
    gaps = gaps + _unexplained(item)
    if not item.get("counter_signal_ids") and not item.get("counter_search"):
        gaps = gaps + ["counter_signal_ids или counter_search (что искал против идеи)"]
    if item["decision"] == "Build" and status != "validated":
        gaps = gaps + ["подтверждённый эксперимент для решения Build, до него ставьте Test"]
    return gaps


def problems(data):
    """Чего не хватает, чтобы опираться на исследование."""
    found = ["profile.%s: не заполнено" % f for f in ("segment", "job", "market")
             if not data["profile"].get(f)]
    if data["signals"] and not data["coverage"]:
        found = found + ["coverage: не записан охват источников"]
    for item in data["opportunities"]:
        status = scoring.evaluate(item, data["signals"], data["experiments"])["status"]
        found = found + ["%s: нужно заполнить %s" % (item["opportunity_id"], g) for g in _card_gaps(item, status)]
    return found
