"""Запись наблюдения: проверка, обезличивание, дедупликация."""
from __future__ import annotations

import hashlib
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit

import rules

TRACKING_PARAMS = frozenset({"ref", "fbclid", "gclid", "igshid", "si"})
REQUIRED = ("source", "checked_at", "evidence_class", "signal_type", "relevance", "summary")
ENUMS = {
    "evidence_class": frozenset(rules.EVIDENCE_CLASSES),
    "signal_type": rules.SIGNAL_TYPES,
    "relevance": rules.RELEVANCE,
    "status": rules.STATUSES,
    "cause": frozenset(rules.CAUSES),
}
IDENTITY = frozenset({"signal_id", "history", "checked_at", "verification"})
# После такой правки прежняя сверка с источником уже ничего не доказывает.
CONTENT = frozenset({"summary", "quote", "evidence_class", "signal_type", "published_at", "author_key", "buyer", "url",
                     "subject", "relevance", "segment_key", "cause", "themes"})


class SignalError(ValueError):
    """Наблюдение не соответствует схеме."""


def check_date(value, field):
    try:
        if len(value) != 10:
            raise ValueError
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise SignalError("%s: нужна дата ГГГГ-ММ-ДД, получено %r" % (field, value)) from None


def canonical_url(url):
    try:
        parts = urlsplit((url or "").strip())
        host, port = (parts.hostname or "").lower(), parts.port
    except (AttributeError, TypeError, ValueError):
        raise SignalError("url: не удалось разобрать %r" % (url,)) from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise SignalError("url: нужна полная ссылка http(s), получено %r" % (url,))
    host = host[4:] if host.startswith("www.") else host
    netloc = "%s:%d" % (host, port) if port else host
    query = sorted(
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")
    )
    suffix = "?" + urlencode(query) if query else ""
    return "https://%s%s%s" % (netloc, parts.path.rstrip("/"), suffix)


def _digest(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def _own_host(value):
    """Домен из любой записи: example.com, www.example.com/, https://example.com/blog."""
    text = value.strip() if isinstance(value, str) else ""
    try:
        host = urlsplit(text if "//" in text else "//" + text).hostname or ""
    except ValueError:
        host = ""
    host = host[4:] if host.startswith("www.") else host.lstrip(".")
    if "." not in host:
        raise SignalError("own_domains: не похоже на домен: %r" % (value,))
    return host


def _is_own(url, own_domains):
    if not isinstance(own_domains, (list, tuple)):
        raise SignalError("own_domains: нужен список доменов")
    host = urlsplit(url).hostname or ""
    return any(host == own or host.endswith("." + own) for own in map(_own_host, own_domains))


def _validate(raw):
    if not isinstance(raw, dict):
        raise SignalError("наблюдение должно быть объектом")
    for field in REQUIRED:
        if not isinstance(raw.get(field), str) or not raw[field].strip():
            raise SignalError("%s: обязательное поле" % field)
    for field, allowed in ENUMS.items():
        if field in raw and (not isinstance(raw[field], str) or raw[field] not in allowed):
            raise SignalError("%s: %r, допустимо %s" % (field, raw[field], ", ".join(sorted(allowed))))
    themes = raw.get("themes")
    if themes is not None and not (isinstance(themes, list) and all(isinstance(t, str) for t in themes)):
        raise SignalError("themes: нужен список строк")
    if "published_at" not in raw:
        raise SignalError("published_at: укажите дату или null, если она неизвестна")
    if raw["evidence_class"] == "vendor_case" and not raw.get("buyer"):
        raise SignalError("buyer: для vendor_case нужен клиент или 'anonymous'")


def normalize_signal(raw, own_domains=()):
    """Вернуть новую проверенную запись. Имя автора заменяется псевдонимом."""
    _validate(raw)
    source = raw["source"].strip().lower()
    if source == rules.INTERNAL_SOURCE:
        if not raw.get("ref"):
            raise SignalError("ref: для внутреннего источника нужна ссылка на запись")
        location, url = str(raw["ref"]), None
    else:
        location = url = canonical_url(raw.get("url"))
        if _is_own(url, own_domains):
            raise SignalError("url из own_domains: собственные материалы не доказывают спрос")
    author = str(raw.get("author") or "").strip().lower()
    author_key = "a_" + _digest(source, author) if author else None
    published = raw["published_at"]
    kept = {k: v for k, v in raw.items() if k not in ("author", "signal_id", "history", "author_key", "verification")}
    return {
        **kept,
        "signal_id": "s_" + _digest(source, location, raw.get("native_id") or author_key or raw.get("buyer") or ""),
        "source": source,
        "url": url,
        "author_key": author_key,
        "checked_at": check_date(raw["checked_at"], "checked_at"),
        "published_at": None if published is None else check_date(published, "published_at"),
    }


def _update(old, new):
    """Обновить запись свежей проверкой, сохранив прежние значения в history."""
    if new["checked_at"] < old["checked_at"]:
        return old, False
    changed = {k: v for k, v in new.items() if k not in IDENTITY and v not in (None, "") and old.get(k) != v}
    if not changed:
        return {**old, "checked_at": new["checked_at"]}, False
    if "status" in changed and not new.get("status_url"):
        changed = {**changed, "status_url": None}
    if old.get("verification") and CONTENT & set(changed):
        changed = {**changed, "verification": None}
    before = {**{k: old.get(k) for k in changed}, "checked_at": old["checked_at"]}
    return {**old, **changed, "checked_at": new["checked_at"], "history": old.get("history", []) + [before]}, True


def merge_signals(existing, incoming):
    """Вернуть (новая база, сводка). Исходные списки не меняются."""
    base = {s["signal_id"]: s for s in existing}
    summary = {"added": [], "updated": [], "unchanged": []}
    for item in incoming:
        key = item["signal_id"]
        if key not in base:
            base, bucket = {**base, key: {"status": "unknown", **item}}, "added"
        else:
            record, changed = _update(base[key], item)
            base, bucket = {**base, key: record}, "updated" if changed else "unchanged"
        summary = {**summary, bucket: summary[bucket] + [key]}
    return list(base.values()), summary
