"""Разбор ответов площадок в кандидаты. Без сети: только превращение текста в записи."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit

MAX_TEXT = 4000
RAW_FIELDS = frozenset({"text", "title", "quoted", "candidate_id"})
MAX_QUOTED = 400


class CollectError(ValueError):
    """Площадка ответила не так, как ожидалось, или запрос задан неверно."""


def _plain(value):
    text = unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", text).strip()[:MAX_TEXT]


def _candidate(**fields):
    key = "|".join((fields["source"], fields["subject"], fields["native_id"]))
    return {**fields, "candidate_id": "c_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]}


def _embedded_json(page, script_id, site):
    match = re.search(r'<script[^>]*id="%s"[^>]*>(.*?)</script>' % re.escape(script_id), page, re.S)
    if not match:
        raise CollectError("%s: страница изменилась, данные не найдены" % site)
    return _json(match[1], site)


def _json(text, site):
    try:
        return json.loads(text)
    except ValueError as error:
        raise CollectError("%s: некорректный ответ (%s)" % (site, error)) from error


def _walk(node, wanted):
    """Все вложенные словари, подходящие под условие. Внутрь найденного не заходит."""
    if isinstance(node, dict):
        return [node] if wanted(node) else [f for v in node.values() for f in _walk(v, wanted)]
    if isinstance(node, list):
        return [f for v in node for f in _walk(v, wanted)]
    return []


def unique(items):
    """Одна запись на отзыв. Площадки повторяют его на странице, полнее та копия, где есть дата."""
    dated_last = sorted(items, key=lambda i: bool(i["published_at"]))
    best = {i["candidate_id"]: i for i in dated_last}
    return [best[key] for key in dict.fromkeys(i["candidate_id"] for i in items)]


def parse_appstore(page, url, product, today):
    data = _embedded_json(page, "serialized-server-data", "App Store")
    reviews = _walk(data, lambda n: "reviewerName" in n and "contents" in n and "id" in n)
    return unique([_candidate(
        source="app store", url=url, native_id=str(r["id"]), author=r["reviewerName"], subject=product,
        published_at=str(r.get("date") or "")[:10] or None, checked_at=today,
        rating=int(r["rating"]) if str(r.get("rating") or "").isdigit() else None,
        title=_plain(r.get("title")), text=_plain(r["contents"])) for r in reviews])


def _appsumo_date(value):
    match = re.match(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})", value or "")
    return datetime.strptime(" ".join(match.groups()), "%b %d %Y").date().isoformat() if match else None


def parse_appsumo(page, slug, section, today):
    data = _embedded_json(page, "__NEXT_DATA__", "AppSumo")
    # Ответы продавца лежат в children найденного комментария, поэтому сюда не попадают.
    comments = _walk(data, lambda n: isinstance(n.get("comment"), str) and "id" in n)
    base = "https://appsumo.com/products/%s/" % slug
    return unique([_candidate(
        source="appsumo", url=base + (c.get("url_path_suffix") or section + "/"), native_id=str(c["id"]),
        author=(c.get("user") or {}).get("username") if isinstance(c.get("user"), dict) else None,
        subject=slug, published_at=_appsumo_date(c.get("submit_date")), checked_at=today, rating=c.get("rating"),
        title=_plain(c.get("title")), text=_plain(c["comment"])) for c in comments])


def parse_github(text, repo, today):
    outsiders = [i for i in _json(text, "GitHub").get("items", [])
                 if i.get("author_association") not in ("OWNER", "MEMBER", "COLLABORATOR")
                 and not i["user"]["login"].endswith("[bot]")]
    return unique([_candidate(
        source="github", url=i["html_url"], native_id=str(i["number"]), author=i["user"]["login"], subject=repo,
        published_at=i["created_at"][:10], checked_at=today, status="open" if i["state"] == "open" else "unknown",
        engagement="реакций %d, комментариев %d" % (i["reactions"]["total_count"], i["comments"]),
        title=_plain(i["title"]), text=_plain(i.get("body"))) for i in outsiders])


def parse_hn(text, subject, today):
    return unique([_candidate(
        source="hacker news", url="https://news.ycombinator.com/item?id=%s" % h["objectID"],
        native_id=str(h["objectID"]), author=h["author"], subject=subject, published_at=h["created_at"][:10],
        checked_at=today, title=_plain(h.get("story_title")), text=_plain(h.get("comment_text")))
        for h in _json(text, "Hacker News").get("hits", [])])


class _Reply(HTMLParser):
    """Отделяет слова автора от процитированных. Цитаты бывают вложенными."""

    QUOTES = frozenset({"aside", "blockquote"})

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.depth, self.own, self.quoted = 0, [], []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.depth += tag in self.QUOTES

    def handle_endtag(self, tag):
        self.depth = max(0, self.depth - (tag in self.QUOTES))

    def handle_data(self, data):
        (self.quoted if self.depth else self.own).append(data)


def _split_reply(page):
    """Вернуть (свои слова, цитаты). Незакрытая разметка [/quote] тоже отделяет чужое."""
    reply = _Reply(page)
    own, quoted = (re.sub(r"\s+", " ", " ".join(parts)).strip() for parts in (reply.own, reply.quoted))
    broken, _, rest = own.rpartition("[/quote]")
    # Где кончается незакрытая цитата, неизвестно, поэтому всё после неё чужое.
    mine, _, unclosed = rest.partition("[quote")
    return mine.strip(), " ".join((quoted, broken, unclosed)).strip()


def forum_name(site):
    host = urlsplit(site).hostname.encode("ascii").decode("idna")
    return host[4:] if host.startswith("www.") else host


def parse_discourse(text, site, subject, today):
    data = _json(text, "Форум")
    if not isinstance(data, dict) or not isinstance(data.get("post_stream"), dict):
        raise CollectError("Форум: ответ изменился, сообщения не найдены")
    topic = "%s/t/%s/%s" % (site, data["slug"], data["id"])
    # post_type 1 - обычное сообщение, остальные создаёт сам форум или модератор.
    replies = [(p, *_split_reply(p.get("cooked") or "")) for p in data["post_stream"].get("posts", []) if p.get("post_type") == 1]
    return unique([_candidate(
        source=forum_name(site), url="%s/%d" % (topic, p["post_number"]),
        native_id="%s-%s" % (data["id"], p["post_number"]), author=p["username"], subject=subject,
        published_at=p["created_at"][:10], checked_at=today, title=_plain(data["title"]),
        text=own[:MAX_TEXT], quoted=quoted[:MAX_QUOTED]) for p, own, quoted in replies if own])


def discourse_size(text):
    """Сколько сообщений в ветке и по сколько их отдаёт форум."""
    data = _json(text, "Форум")
    return int(data.get("posts_count") or 0), int(data.get("chunk_size") or 20)


def apply_labels(candidates, labels):
    """Соединить кандидатов с оценкой исследователя. Сырой текст в базу не попадает."""
    by_id = {c["candidate_id"]: c for c in candidates}
    unknown = [str(label.get("candidate_id")) for label in labels if label.get("candidate_id") not in by_id]
    if unknown:
        raise CollectError("нет таких кандидатов: %s" % ", ".join(unknown))
    merged = [{**by_id[label["candidate_id"]], **label} for label in labels]
    signals = [{k: v for k, v in m.items() if k not in RAW_FIELDS} for m in merged]
    return signals, len(by_id) - len({label["candidate_id"] for label in labels})
