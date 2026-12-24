#!/usr/bin/env python3
"""Сбор кандидатов: appstore, appsumo, github, hn, discourse. Затем label соединяет их с оценкой."""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from urllib.parse import urlencode, urlsplit

import collectors
import store
from collectors import CollectError
from robots import allowed
from signals import check_date

AGENT = "research-client"
TIMEOUT = 20
PAUSE = 0.5
TOPIC_PATH = r"(.*?)/t/(?:[^/]*[^/\d][^/]*/)?(\d+)(?:/\d+)?/?"


def open_url(url, headers):
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read().decode("utf-8", "replace")


def _fetch(url, headers=None):
    """Вернуть (текст, причина отказа)."""
    try:
        return open_url(url, {"User-Agent": AGENT, **(headers or {})}), None
    except urllib.error.HTTPError as error:
        return None, "HTTP %d" % error.code
    except (urllib.error.URLError, OSError) as error:
        return None, "нет ответа: %s" % getattr(error, "reason", error)


def _fetch_pages(urls, parse):
    """Прочитать страницы одного сайта, если robots.txt это разрешает."""
    parts = urlsplit(urls[0])
    rules, refusal = _fetch("%s://%s/robots.txt" % (parts.scheme, parts.netloc))
    if refusal and refusal != "HTTP 404":
        return [], ["robots.txt недоступен (%s)" % refusal], 0
    items, problems, read = [], [], 0
    for url in urls:
        if not allowed(rules or "", AGENT, url):
            problems = problems + ["%s: запрещено robots.txt" % url]
            continue
        time.sleep(PAUSE)
        text, refusal = _fetch(url)
        if refusal:
            problems = problems + ["%s: %s" % (url, refusal)]
            continue
        items, read = items + parse(text, url), read + 1
    return items, problems, read


def appstore(args, today):
    countries = args.countries.lower().split(",")
    if not re.fullmatch(r"\d+", args.app) or not all(re.fullmatch(r"[a-z]{2}", c) for c in countries):
        raise CollectError("--app: только цифры, --countries: двухбуквенные коды через запятую")
    urls = ["https://apps.apple.com/%s/app/id%s?see-all=reviews" % (c, args.app) for c in countries]
    note = "Страница показывает до 20 отзывов на страну, их выбирает App Store"
    return _fetch_pages(urls, lambda t, u: collectors.parse_appstore(t, u, args.product, today)) + (note,)


def appsumo(args, today):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.product):
        raise CollectError("--product: имя из адреса страницы, например my-tool")
    sections = ("reviews", "questions")
    urls = ["https://appsumo.com/products/%s/%s/" % (args.product, s) for s in sections]
    note = "Страница показывает до 10 отзывов и 5 вопросов, публика ищет скидки"
    return _fetch_pages(urls, lambda t, u: collectors.parse_appsumo(
        t, args.product, u.rstrip("/").rsplit("/", 1)[1], today)) + (note,)


def github(args, today):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        raise CollectError("--repo: нужен вид владелец/проект")
    query = {"q": "repo:%s is:issue created:>=%s" % (args.repo, args.since), "sort": "reactions", "per_page": 60}
    text, refusal = _fetch("https://api.github.com/search/issues?" + urlencode(query),
                           {"Accept": "application/vnd.github+json"})
    items = collectors.parse_github(text, args.repo, today) if text else []
    return items, [refusal] if refusal else [], 1 if text else 0, "До 60 самых заметных обращений"


def hn(args, today):
    since = int(time.mktime(date.fromisoformat(args.since).timetuple()))
    query = {"query": args.query, "tags": "comment", "numericFilters": "created_at_i>%d" % since, "hitsPerPage": 50}
    text, refusal = _fetch("https://hn.algolia.com/api/v1/search?" + urlencode(query))
    items = collectors.parse_hn(text, args.query, today) if text else []
    return items, [refusal] if refusal else [], 1 if text else 0, "До 50 комментариев, много анонсов своих продуктов"


def _topic(url):
    """Вернуть (адрес форума, номер ветки). Форум может стоять в подпапке и на кириллическом домене."""
    hint = "--url: нужен адрес ветки https://форум/t/название/123"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii")
        port = ":%d" % parts.port if parts.port else ""
    except ValueError as error:
        raise CollectError(hint) from error
    match = re.fullmatch(TOPIC_PATH, parts.path)
    if parts.scheme != "https" or not host or parts.username or not match:
        raise CollectError(hint)
    return "https://%s%s%s" % (host, port, match[1]), match[2]


def discourse(args, today):
    """Ветка форума на Discourse: последние страницы, слова автора отдельно от цитат."""
    site, topic = _topic(args.url)
    if not re.fullmatch(r"[1-9]\d?", args.pages):
        raise CollectError("--pages: от 1 до 99")
    address = "%s/t/%s.json?page=" % (site, topic)
    parse = lambda t, _: [(collectors.discourse_size(t), collectors.parse_discourse(t, site, args.product, today))]
    first, problems, read = _fetch_pages([address + "1"], parse)
    if not first:
        return [], problems, read, "Ветка не прочитана"
    total, size = first[0][0]
    last = max(1, -(-total // size))
    wanted = [n for n in range(max(1, last - int(args.pages) + 1), last + 1) if n > 1]
    rest, more, extra = _fetch_pages([address + str(n) for n in wanted], parse) if wanted else ([], [], 0)
    items = [item for _, posts in first + rest for item in posts]
    note = "Прочитано сообщений со словами автора: %d из %d в ветке" % (len(items), total)
    return items, problems + more, read + extra, note


def collect(args):
    today = date.today().isoformat()
    since = check_date(args.since or (date.today() - timedelta(days=365)).isoformat(), "--since")
    args = argparse.Namespace(**{**vars(args), "since": since})
    items, problems, read, note = args.run(args, today)
    fresh = [i for i in collectors.unique(items) if not i["published_at"] or i["published_at"] >= since]
    store.write_jsonl(args.out, fresh)
    coverage = {
        "source": args.command_source(args), "pass": args.command_pass(args), "found": len(fresh),
        "status": "unavailable" if not read else "partial", "period_from": since, "period_to": today,
        "checked_at": today, "note": "; ".join([note] + problems)}
    print(json.dumps({"out": args.out, "coverage": coverage}, ensure_ascii=False, indent=2))
    return 0


def label(args):
    signals, skipped = collectors.apply_labels(store.read_jsonl(args.candidates), store.read_jsonl(args.labels))
    store.write_jsonl(args.out, signals)
    print(json.dumps({"out": args.out, "signals": len(signals), "read_but_not_used": skipped}, ensure_ascii=False))
    return 0


def _forum_name(args):
    return collectors.forum_name(_topic(args.url)[0])


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sites = (
        ("appstore", "app store", appstore, (("--app", None), ("--product", None), ("--countries", "us,gb,ca,au")),
         lambda a: "отзывы %s: %s" % (a.product, a.countries)),
        ("appsumo", "appsumo", appsumo, (("--product", None),), lambda a: "отзывы и вопросы %s" % a.product),
        ("github", "github", github, (("--repo", None),), lambda a: "обращения %s" % a.repo),
        ("hn", "hacker news", hn, (("--query", None),), lambda a: "комментарии: %s" % a.query),
        ("discourse", _forum_name, discourse, (("--url", None), ("--product", None), ("--pages", "25")),
         lambda a: "ветка %s" % a.url),
    )
    for name, source, run, options, describe in sites:
        command = commands.add_parser(name)
        for option, default in options:
            command.add_argument(option, required=default is None, default=default)
        command.add_argument("--since", help="ГГГГ-ММ-ДД, по умолчанию год назад")
        command.add_argument("--out", required=True)
        command.set_defaults(handler=collect, run=run, command_source=source if callable(source) else lambda _, s=source: s, command_pass=describe)
    joining = commands.add_parser("label")
    for option in ("--candidates", "--labels", "--out"):
        joining.add_argument(option, required=True)
    joining.set_defaults(handler=label)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (ValueError, OSError) as error:
        print("Ошибка: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
