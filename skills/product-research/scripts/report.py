"""HTML-отчёт по накопленной базе."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from html import escape

import rules
from records import watermarks
from scoring import independent_sources, is_message, rank

STATUS_LABELS = {
    "validated": "Подтверждено тестом", "qualified": "Готово к тесту",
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
FIELDS = (
    ("Кто", "segment"), ("Задача", "job"), ("Триггер", "trigger"), ("Проблема", "problem"),
    ("Что есть сейчас", "current_state"), ("Альтернативы", "alternatives"), ("Решение", "solution"),
    ("Первая версия", "mvp"), ("Оффер", "offer"), ("Тип доработки", "fit_type"), ("Цена", "price"),
    ("Гипотеза цены", "price_hypothesis"), ("Модель ценности", "value_model"), ("Пилот", "pilot_offer"),
    ("Стоимость внедрения", "delivery_cost"), ("Экономика", "unit_economics"), ("Канал", "channel"),
    ("Кандидаты", "prospects"), ("Почему может не сработать", "critique"), ("Эксперимент", "experiment"),
    ("Основания оценок", "factor_notes"), ("Решение команды", "decision"), ("Пересмотр", "review_on"),
)
MODE_LABELS = {"features": "Фичи", "segments": "Подниши", "niches": "Новые ниши"}
STYLE = """
:root{color-scheme:light dark}
body{font:16px/1.55 system-ui,sans-serif;max-width:920px;margin:0 auto;padding:32px 20px}
h1{font-size:28px;line-height:1.2}h2{margin-top:44px}h3{margin:22px 0 6px}article h3{margin-top:0}
.table{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #8885;vertical-align:top}
article{border-top:1px solid #8888;padding:22px 0}dt{font-weight:600;margin-top:10px}dd{margin:0}
.meta{opacity:.75}a{overflow-wrap:anywhere}
"""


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


def _evidence(signal):
    label = escape(rules.EVIDENCE_CLASSES.get(signal["evidence_class"], signal["evidence_class"]).split(" (")[0].split(":")[0])
    place = escape(signal["source"])
    link = '<a href="%s">%s</a>' % (escape(signal["url"], quote=True), place) if signal.get("url") else place
    published = escape(signal.get("published_at") or "дата неизвестна")
    return "<li>%s <span class=meta>%s · %s · %s</span></li>" % (escape(signal["summary"]), label, link, published)


def _card(item, by_id):
    details = "".join("<dt>%s</dt><dd>%s</dd>" % (label, _text(item[key])) for label, key in FIELDS if item.get(key))
    caps = "<dt>Оценки снижены</dt><dd>%s</dd>" % _text(item["caps"]) if item["caps"] else ""
    evidence = "".join(_evidence(by_id[i]) for i in item.get("signal_ids", [])) or "<li>нет</li>"
    against = [by_id[i] for i in item.get("counter_signal_ids", [])]
    counter = "<dt>Против</dt><dd><ul>%s</ul></dd>" % "".join(map(_evidence, against)) if against else ""
    meta = "%s · балл %s · уверенность %s · независимых клиентов %d, из целевого сегмента %d" % (
        STATUS_LABELS[item["status"]], item["score"], item["confidence"], item["independent_customers"],
        item["target_customers"])
    return "<article><h3>%s</h3><p class=meta>%s</p><dl>%s%s<dt>Доказательства</dt><dd><ul>%s</ul></dd>%s</dl></article>" % (
        escape(item["title"]), meta, details, caps, evidence, counter)


def _summary(items):
    rows = [(i["title"], STATUS_LABELS[i["status"]], i["score"], i["independent_customers"],
             i["target_customers"], i["decision"]) for i in items]
    return _table(("Возможность", "Статус", "Балл", "Клиентов", "Из сегмента", "Решение"), rows)


def _mode_section(mode, items, by_id):
    groups = (("Сделать или проверить", [i for i in items if not is_message(i)]),
              ("Рассказать о том, что уже есть", [i for i in items if is_message(i)]))
    tables = "".join("<h3>%s</h3>%s" % (label, _summary(group)) for label, group in groups if group)
    return "<h2>%s</h2>%s%s" % (MODE_LABELS[mode], tables, "".join(_card(i, by_id) for g in groups for i in g[1]))


def report_period(profile):
    months = profile.get("period_months")
    return months if isinstance(months, int) and not isinstance(months, bool) and months > 0 else 12


def render(data, day):
    signals = data["signals"]
    by_id = {s["signal_id"]: s for s in signals}
    ranked = rank(data["opportunities"], signals, data["experiments"])
    sections = "".join(
        _mode_section(mode, [i for i in ranked if i["mode"] == mode], by_id)
        for mode in rules.MODES if any(i["mode"] == mode for i in ranked))
    numbers = stats(signals, report_period(data["profile"]))
    sample = _table(("Источник", "Наблюдений"), numbers["by_source"].items())
    passes = _table(("Источник", "Проход", "Статус", "Прочитано", "Ограничения"),
                    [(c["source"], c["pass"], c["status"], c.get("found", "?"), c.get("note") or "")
                     for c in data["coverage"]])
    covered = _table(("Источник", "Проход", "Охвачено до", "Последний статус"),
                     [(w["source"], w["pass"], w["covered_to"] or "нет", w["last_status"])
                      for w in watermarks(data["coverage"])])
    title = "Исследование: %s" % escape(str(data["profile"].get("name") or "без названия"))
    return """<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><style>%s</style></head><body>
<h1>%s</h1><p class="meta">%s · наблюдений %d, из них от клиентов %d · независимых источников %d · из целевого сегмента %d · старше периода %d</p>
%s
<h2>Выборка и охват</h2><p>Частоты описывают собранную выборку, а не весь рынок.</p>%s%s%s
</body></html>
""" % (title, STYLE, title, escape(day), numbers["total"], numbers["first_party"], numbers["independent_sources"],
       numbers["target_segment"], numbers["older_than_period"],
       sections or "<p>Значимых сигналов нет. Охват проверки указан ниже.</p>", sample, passes, covered)
