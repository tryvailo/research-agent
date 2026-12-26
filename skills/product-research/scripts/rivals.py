"""Конкуренты: сколько клиентов недовольны, чем именно и что болит сразу у нескольких."""
from __future__ import annotations

import rules
from scoring import independent_sources, is_wrong

TOP_THEMES = 5
NO_THEME = "без темы"


def _key(name):
    return str(name or "").strip().casefold()


def list_problems(profile):
    """Ошибки списка конкурентов в профиле."""
    listed = profile.get("competitors") or []
    if not isinstance(listed, list) or not all(isinstance(c, dict) for c in listed):
        return ["profile.competitors: нужен список объектов name, type"]
    found = []
    for number, item in enumerate(listed, 1):
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            found = found + ["profile.competitors[%d].name: не заполнено" % number]
        if not isinstance(item.get("type"), str) or item["type"] not in rules.RIVAL_TYPES:
            found = found + ["profile.competitors[%d].type: допустимо %s" % (number, ", ".join(rules.RIVAL_TYPES))]
        aliases = item.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(a, str) and a.strip() for a in aliases):
            found = found + ["profile.competitors[%d].aliases: нужен список непустых названий" % number]
    if found:
        return found
    # Одно имя у двух конкурентов посчитало бы одну жалобу дважды и придумало бы общую боль рынка.
    names = [name for item in listed for name in _names(item)]
    return ["profile.competitors: название повторяется у разных конкурентов"] if len(set(names)) < len(names) else []


def listed(profile):
    return [] if list_problems(profile) else profile.get("competitors") or []


def _names(rival):
    return {_key(rival["name"])} | {_key(a) for a in rival.get("aliases", [])}


def signals_of(rival, signals):
    """Слова клиентов об этом конкуренте."""
    names = _names(rival)
    return [s for s in signals if _key(s.get("subject")) in names and s["evidence_class"] in rules.FIRST_PARTY
            and s["relevance"] != "low" and not is_wrong(s)]


def negative(signals):
    return [s for s in signals if s.get("signal_type") in rules.NEGATIVE_TYPES and not is_wrong(s)]


def _people(signals):
    return len(independent_sources(signals, rules.FIRST_PARTY))


def _by_theme(signals):
    names = {_key(t): str(t).strip() for s in signals for t in (s.get("themes") or [NO_THEME])}
    rows = [{"theme": label, "customers": _people([s for s in signals if key in map(_key, s.get("themes") or [NO_THEME])])}
            for key, label in names.items()]
    return sorted(rows, key=lambda r: -r["customers"])


def _row(rival, signals):
    ours = signals_of(rival, signals)
    bad = negative(ours)
    causes = {c: _people([s for s in bad if s.get("cause") == c]) for c in rules.CAUSES}
    return {
        "name": rival["name"], "type": rival["type"], "customers": _people(ours), "unhappy": _people(bad),
        "left": _people([s for s in bad if s.get("signal_type") == "churn"]),
        "happy": _people([s for s in ours if s.get("signal_type") == "praise"]),
        "themes": _by_theme(bad)[:TOP_THEMES],
        "causes": {c: n for c, n in sorted(causes.items(), key=lambda p: -p[1]) if n},
    }


def _shared(rivals, signals):
    """Темы, на которые жалуются у двух конкурентов и больше: это боль рынка, а не одного продукта."""
    bad = {r["name"]: negative(signals_of(r, signals)) for r in rivals}
    themes = _by_theme([s for items in bad.values() for s in items])
    rows = [{**t, "rivals": [name for name, items in bad.items()
                             if any(_key(t["theme"]) in map(_key, s.get("themes") or []) for s in items)]}
            for t in themes]
    return [r for r in rows if len(r["rivals"]) > 1]


def summary(data):
    rivals, signals = listed(data["profile"]), data["signals"]
    known = {name for r in rivals for name in _names(r)}
    others = {_key(s.get("subject")): s["subject"] for s in negative(signals)
              if s.get("subject") and s["evidence_class"] in rules.FIRST_PARTY and _key(s["subject"]) not in known}
    rows = sorted((_row(r, signals) for r in rivals), key=lambda r: (list(rules.RIVAL_TYPES).index(r["type"]), -r["unhappy"]))
    return {"rivals": rows, "shared": _shared(rivals, signals), "unlisted": list(others.values())}


def problems(data):
    """Чего не хватает в изучении конкурентов. Для поиска рынка без продукта не требуется."""
    profile = data["profile"]
    wrong = list_problems(profile)
    if wrong or profile.get("kind") != "product":
        return wrong
    direct = [r for r in listed(profile) if r["type"] == "direct"]
    if not direct:
        return ["profile.competitors: нет ни одного прямого конкурента (type: direct)"]
    found = []
    for rival in direct:
        bad = negative(signals_of(rival, data["signals"]))
        if not bad and not rival.get("complaints_note"):
            found = found + ["%s: нет недовольства клиентов. Соберите жалобы или объясните в complaints_note, что прочитано"
                             % rival["name"]]
        if bad and not rival.get("insight"):
            found = found + ["%s: напишите insight, вывод из жалоб" % rival["name"]]
    return found
