"""HTML-отчёт по накопленной базе."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from html import escape
from pathlib import Path

import rivals
import rules
from records import watermarks
from scoring import independent_sources, is_fix, is_message, rank, same_side

STATUS_LABELS = {
    "fix": "Сначала исправить", "validated": "Подтверждено тестом", "qualified": "Есть голос целевого сегмента",
    "adjacent": "Голос похожего рынка", "hypothesis": "Мало доказательств", "rejected": "Отклонено тестом",
}
KEY_LABELS = {
    "hypothesis": "гипотеза", "audience": "аудитория", "channel": "канал", "baseline": "исходный уровень",
    "metric": "метрика", "success": "порог успеха", "stop": "порог остановки", "days": "дней", "cost_cap": "лимит затрат",
    "frequency": "частота", "impact": "влияние", "strategic_fit": "соответствие стратегии", "effort": "трудоёмкость",
    "pain": "боль", "product_fit": "соответствие продукту", "willingness_to_pay": "готовность платить",
    "channel_access": "доступ к каналу", "differentiation": "отличие", "scaling_ease": "масштабирование",
    "repeatability": "повторяемость", "economic_value": "деньги", "buyer_access": "доступ к покупателю",
    "common_core": "общее ядро", "delivery_ease": "простота внедрения",
}
DETAILS = (
    ("Кто", "segment"), ("Задача", "job"), ("Триггер", "trigger"), ("Альтернативы", "alternatives"),
    ("Первая версия", "mvp"), ("Как назвать клиенту", "offer"), ("Тип доработки", "fit_type"), ("Цена", "price"),
    ("Гипотеза цены", "price_hypothesis"), ("Модель ценности", "value_model"), ("Пилот", "pilot_offer"),
    ("Стоимость внедрения", "delivery_cost"), ("Экономика", "unit_economics"), ("Канал", "channel"),
    ("Кандидаты", "prospects"), ("Что искали против", "counter_search"), ("Основания оценок", "factor_notes"),
    ("Пересмотр", "review_on"),
)
TRANSFER_LABELS = (
    ("Источник", "source"), ("Что переносится", "principle"), ("Чем наш рынок отличается", "differences"),
    ("Экономика", "economics"), ("Чего система не делает сама", "boundaries"), ("Условия запуска", "gates"),
)
MODE_LABELS = {"features": "Идеи", "segments": "Подниши", "niches": "Новые ниши"}
DECISION_LABELS = {"Build": "Делать", "Test": "Проверить", "Position": "Рассказать", "Monitor": "Наблюдать", "Defer": "Отложить"}
VOICE_ORDER = {"payment": 0, "behavior": 1, "voice": 2, "vendor_case": 3, "market_fact": 4, "commentary": 5}
RELEVANCE_ORDER = {"high": 0, "medium": 1, "low": 2}
PLAN_ORDER = ("hypothesis", "audience", "channel", "baseline", "metric", "success", "stop", "days", "cost_cap")
SHOWN_VOICES = 4
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
STYLE_FILE = Path(__file__).resolve().parents[1] / "assets" / "report.css"


def _is_old(signal, months):
    if not signal.get("published_at"):
        return False
    oldest = date.fromisoformat(signal["checked_at"]) - timedelta(days=round(months * 365.25 / 12))
    return date.fromisoformat(signal["published_at"]) < oldest


def stats(signals, months=12):
    def count(field):
        return dict(Counter(str(s.get(field) or "не указано") for s in signals).most_common())

    return {
        "total": len(signals),
        "first_party": sum(1 for s in signals if s["evidence_class"] in rules.FIRST_PARTY),
        "independent_sources": len(independent_sources(signals)),
        "target_segment": len(independent_sources([s for s in signals if s["relevance"] == "high"], rules.FIRST_PARTY)),
        "older_than_period": sum(1 for s in signals if _is_old(s, months)),
        "undated": sum(1 for s in signals if not s.get("published_at")),
        "by_source": count("source"), "by_evidence_class": count("evidence_class"),
        "by_signal_type": count("signal_type"), "by_subject": count("subject"),
        "by_theme": dict(Counter(str(t) for s in signals for t in (s.get("themes") or [])).most_common()),
    }


def _text(value):
    if isinstance(value, dict):
        return "; ".join("%s: %s" % (escape(KEY_LABELS.get(k, str(k))), escape(str(v))) for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(escape(str(v)) for v in value)
    return escape(str(value))


def _table(headers, rows):
    head = "".join("<th>%s</th>" % escape(h) for h in headers)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _text(c) for c in row) for row in rows)
    return '<div class="table"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (head, body)


def _day(value):
    if not value:
        return "дата неизвестна"
    year, month, day = value.split("-")
    return "%d %s %s" % (int(day), MONTHS[int(month) - 1], year)


def _voice(signal):
    kind = rules.EVIDENCE_CLASSES[signal["evidence_class"]].split(" (")[0].split(":")[0]
    place = escape(signal["source"])
    link = '<a href="%s">%s</a>' % (escape(signal["url"], quote=True), place) if signal.get("url") else place
    subject = escape(str(signal["subject"])) + " · " if signal.get("subject") else ""
    return "<li>%s<span>%s%s · %s · %s</span></li>" % (
        escape(signal["summary"]), subject, escape(kind), _day(signal.get("published_at")), link)


def _strongest_first(signals):
    """Сначала целевой сегмент, внутри него дела важнее слов, потом свежие."""
    recent = sorted(signals, key=lambda s: s.get("published_at") or "", reverse=True)
    return sorted(recent, key=lambda s: (RELEVANCE_ORDER[s["relevance"]], VOICE_ORDER[s["evidence_class"]]))


def _voices(title, signals):
    if not signals:
        return ""
    rows = [_voice(s) for s in _strongest_first(signals)]
    hidden = rows[SHOWN_VOICES:]
    more = "<details><summary>Ещё %d</summary><ul class=voices>%s</ul></details>" % (len(hidden), "".join(hidden))
    return "<h4>%s</h4><ul class=voices>%s</ul>%s" % (title, "".join(rows[:SHOWN_VOICES]), more if hidden else "")


def _block(title, value, box=False):
    if not value:
        return ""
    return "<section%s><h4>%s</h4><p>%s</p></section>" % (" class=box" if box else "", title, _text(value))


def _plan(test):
    """Строки плана в порядке работы: кого, что мерить, когда успех и когда остановиться."""
    if not isinstance(test, dict):
        return _block("Как проверить", test)
    keys = [k for k in PLAN_ORDER if k in test] + [k for k in test if k not in PLAN_ORDER]
    rows = "".join("<li>%s: %s</li>" % (escape(KEY_LABELS.get(k, str(k))), _text(test[k])) for k in keys)
    return "<section><h4>Как проверить</h4><ul>%s</ul></section>" % rows if rows else ""


def _linked(value):
    """Экранировать текст, а адреса в нём сделать ссылками."""
    parts = re.split(r"(https?://[^\s<>\"']*[^\s<>\"'.,;:!?)])", str(value))
    return "".join('<a href="%s">%s</a>' % (escape(p, quote=True), escape(p)) if i % 2 else escape(p)
                   for i, p in enumerate(parts))


def _fix_card(item):
    return "<article><h3>%s</h3><p>%s</p><section><h4>Чем проверено</h4><p>%s</p></section>%s</article>" % (
        escape(item["title"]), _text(item["problem"]), _linked(item["proof"]), _block("Что предлагаем", item["solution"], box=True))


def _transfer(case):
    """Чужой кейс: цифры показываем вместе с тем, от чего они посчитаны."""
    if not isinstance(case, dict):
        return ""
    claims = case.get("claims") if isinstance(case.get("claims"), list) else []
    rows = [[c.get(f) or "" for f in rules.CLAIM_FIELDS] for c in claims if isinstance(c, dict)]
    table = _table(("Цифра", "Кто заявил", "От чего считали", "Было до", "Период", "Контрольная группа"), rows) if rows else ""
    parts = "".join("<li>%s: %s</li>" % (label, _linked(case[key])) for label, key in TRANSFER_LABELS if case.get(key))
    return "<details><summary>Чужой кейс, из которого взята идея</summary>%s<ul>%s</ul></details>" % (table, parts)


def _linked_voices(item, by_id):
    """Голоса карточки. Другую сторону показываем отдельно: она не доказывает этот спрос."""
    linked = [by_id[i] for i in item.get("signal_ids", [])]
    ours = same_side(linked, item.get("segment_key"))
    others = [s for s in linked if s not in ours]
    customers = [s for s in ours if s["evidence_class"] in rules.FIRST_PARTY]
    market = [s for s in ours if s not in customers]
    return (_voices("Что говорят люди", customers) or "<p class=meta>Голосов клиентов не найдено.</p>") + _voices(
        "Что говорит рынок: поставщики, цены, эксперты", market) + _voices(
        "Голоса другой стороны, в оценку не входят", others)


def _card(item, by_id):
    rows = [(label, item[key]) for label, key in DETAILS if item.get(key)]
    scores = "балл %s, уверенность %s; %s" % (item["score"], item["confidence"], "; ".join(
        "%s %s" % (KEY_LABELS.get(k, k), v) for k, v in item["factors"].items()))
    rows = rows + [("Оценка", scores)] + ([("Оценки снижены", item["caps"])] if item["caps"] else [])
    details = "".join("<dt>%s</dt><dd>%s</dd>" % (label, _text(value)) for label, value in rows)
    chip = "<b class=%s>%s</b> · независимых клиентов %d, из целевого сегмента %d · %s" % (
        item["status"], STATUS_LABELS[item["status"]], item["independent_customers"], item["target_customers"],
        DECISION_LABELS[item["decision"]].lower())
    return "<article><h3>%s</h3><p class=chip>%s</p><p>%s</p>%s<div class=two>%s%s</div>%s%s%s%s<details><summary>Подробности и оценка</summary><dl>%s</dl></details></article>" % (
        escape(item["title"]), chip, _text(item["problem"]),
        _linked_voices(item, by_id),
        _block("Что уже есть", item.get("current_state")), _block("Что предлагаем", item.get("solution")),
        _block("Почему может не сработать", item.get("critique"), box=True),
        _voices("Голоса против", [by_id[i] for i in item.get("counter_signal_ids", [])]),
        _plan(item.get("experiment")), _transfer(item.get("transfer")), details)


def _summary(items):
    rows = [(i["title"], i["independent_customers"], i["target_customers"], DECISION_LABELS[i["decision"]]) for i in items]
    return _table(("Возможность", "Клиентов", "Из сегмента", "Что делать"), rows)


def _mode_section(mode, items, by_id):
    groups = (("Сделать или проверить", [i for i in items if not is_message(i)]),
              ("Рассказать о том, что уже есть", [i for i in items if is_message(i)]))
    parts = "".join("<h3>%s</h3>%s%s" % (label, _summary(group), "".join(_card(i, by_id) for i in group))
                    for label, group in groups if group)
    return "<h2>%s</h2>%s" % (MODE_LABELS[mode], parts)


def report_period(profile):
    months = profile.get("period_months")
    return months if isinstance(months, int) and not isinstance(months, bool) and months > 0 else 12


def _rival_card(rival, row, signals):
    ours = rivals.signals_of(rival, signals)
    causes = ", ".join("%s: %d" % (rules.CAUSES[c], n) for c, n in row["causes"].items())
    chip = "%s · клиентов %d, недовольны %d, ушли %d" % (rules.RIVAL_TYPES[row["type"]], row["customers"], row["unhappy"], row["left"])
    praise = [s for s in ours if s.get("signal_type") == "praise"]
    return "<article><h3>%s</h3><p class=chip>%s</p>%s%s%s%s%s</article>" % (
        escape(rival["name"]), chip, _block("Вывод", rival.get("insight"), box=True),
        _block("Причины", causes), _voices("Чем недовольны", rivals.negative(ours)),
        _block("Почему жалоб нет", rival.get("complaints_note")), _voices("За что хвалят", praise))


def _rivals_section(data):
    """Недовольство клиентов по каждому конкуренту и то, что болит сразу у нескольких."""
    found = rivals.summary(data)
    by_name = {r["name"]: r for r in rivals.listed(data["profile"])}
    if not by_name:
        return ""
    rows = [(r["name"], rules.RIVAL_TYPES[r["type"]], r["customers"], r["unhappy"], r["left"],
             ", ".join("%s (%d)" % (t["theme"], t["customers"]) for t in r["themes"][:3]) or "не найдено") for r in found["rivals"]]
    table = _table(("Конкурент", "Тип", "Клиентов", "Недовольны", "Ушли", "Чем недовольны чаще"), rows)
    shared = "".join("<li>%s: %s, недовольных %d</li>" % (escape(g["theme"]), escape(", ".join(g["rivals"])), g["customers"])
                     for g in found["shared"])
    common = "<h3>Общая боль рынка</h3><p>На это жалуются у нескольких конкурентов сразу.</p><ul>%s</ul>" % shared if shared else ""
    cards = "".join(_rival_card(by_name[r["name"]], r, data["signals"]) for r in found["rivals"]
                    if r["customers"] or by_name[r["name"]].get("insight") or by_name[r["name"]].get("complaints_note"))
    return ("<h2>Чем недовольны клиенты конкурентов</h2><p>Числа описывают прочитанные отзывы, а не всех клиентов."
            "</p>%s%s%s" % (table, common, cards))


def _limits(data, numbers):
    """Что не удалось услышать. Стоит до таблиц, потому что меняет доверие к выводам."""
    gaps = ["%s, %s: %s" % (c["source"], c["pass"], c["note"]) for c in data["coverage"]
            if c["status"] == "unavailable" and c.get("note")]
    if numbers["older_than_period"]:
        gaps = gaps + ["Наблюдений старше выбранного периода: %d" % numbers["older_than_period"]]
    return "<ul>%s</ul>" % "".join("<li>%s</li>" % escape(g) for g in gaps) if gaps else ""


def _sample(data, numbers):
    sources = _table(("Источник", "Наблюдений"), numbers["by_source"].items())
    passes = _table(("Источник", "Проход", "Статус", "Прочитано", "Ограничения"),
                    [(c["source"], c["pass"], c["status"], c.get("found", "?"), c.get("note") or "")
                     for c in data["coverage"]])
    covered = _table(("Источник", "Проход", "Охвачено до", "Последний статус"),
                     [(w["source"], w["pass"], w["covered_to"] or "нет", w["last_status"])
                      for w in watermarks(data["coverage"])])
    return "<details><summary>Все источники и проходы</summary>%s%s%s</details>" % (sources, passes, covered)


def render(data, day, lead=""):
    signals = data["signals"]
    by_id = {s["signal_id"]: s for s in signals}
    ranked = rank(data["opportunities"], signals, data["experiments"])
    fixes = [i for i in ranked if is_fix(i)]
    ideas = [i for i in ranked if not is_fix(i)]
    sections = "".join(
        _mode_section(mode, [i for i in ideas if i["mode"] == mode], by_id)
        for mode in rules.MODES if any(i["mode"] == mode for i in ideas))
    first = "<h2>Сначала исправить</h2>%s" % "".join(map(_fix_card, fixes)) if fixes else ""
    numbers = stats(signals, report_period(data["profile"]))
    title = "Исследование: %s" % escape(str(data["profile"].get("name") or "без названия"))
    return """<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><style>%s</style></head><body><main>
<h1>%s</h1><p class="meta">%s. Наблюдений %d, из них от клиентов %d. Независимых источников %d, из целевого сегмента %d.</p>
%s%s%s%s
<h2>Насколько этому верить</h2><p>Частоты описывают собранную выборку, а не весь рынок.</p>%s%s
</main></body></html>
""" % (title, STYLE_FILE.read_text(encoding="utf-8"), title, _day(day), numbers["total"], numbers["first_party"],
       numbers["independent_sources"], numbers["target_segment"],
       '<p class="lead">%s</p>' % escape(lead) if lead else "", first,
       sections or "<p>%s Охват проверки указан ниже.</p>" % (
           "Идей с доказательствами пока нет." if fixes else "Значимых сигналов нет."),
       _rivals_section(data),
       _limits(data, numbers), _sample(data, numbers))
