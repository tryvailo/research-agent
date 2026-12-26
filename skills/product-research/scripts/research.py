#!/usr/bin/env python3
"""База исследования: init, add, find, stats, rivals, score, verify, watermarks, check, report."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import records
import report
import rivals
import rules
import scoring
import store
import verify
from signals import check_date, merge_signals, normalize_signal

ASSETS = Path(__file__).resolve().parents[1] / "assets"
PARSERS = {"opportunities": records.opportunity, "experiments": records.experiment, "coverage": records.coverage}
KEYS = {"opportunities": "opportunity_id", "experiments": "experiment_id"}


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def init(root, args):
    profile = json.loads((ASSETS / "profile.json").read_text(encoding="utf-8"))
    files = {"profile.json": json.dumps({**profile, "name": args.name, "kind": args.kind},
                                        ensure_ascii=False, indent=2) + "\n"}
    files = {**files, **{name: (ASSETS / name).read_text(encoding="utf-8")
                         for name in ("plan.md", "scope.md", "decisions.md", "watchlist.csv")}}
    files = {**files, **{name + ".jsonl": "" for name in store.COLLECTIONS}}
    created = [name for name in files if not (root / name).exists()]
    for name in created:
        store.write_text(root / name, files[name])
    show({"root": str(root), "created": created})
    return 0


def _parse_batch(raw_items, parser):
    parsed = []
    for number, raw in enumerate(raw_items, 1):
        try:
            parsed = parsed + [parser(raw)]
        except ValueError as error:
            raise store.StoreError("строка %d: %s" % (number, error)) from error
    return parsed


def add(root, args):
    data = store.load(root)
    raw_items = store.read_jsonl(args.file)
    target = root / (args.collection + ".jsonl")
    if args.collection == "signals":
        own = data["profile"].get("own_domains") or []
        items = _parse_batch(raw_items, lambda raw: normalize_signal(records.check_segment(raw, data["profile"]), own))
        merged, summary = merge_signals(data["signals"], items)
    else:
        items = _parse_batch(raw_items, lambda raw: PARSERS[args.collection](raw, data))
        key = KEYS.get(args.collection)
        merged = records.upsert(data[args.collection], items, key) if key else data[args.collection] + items
        summary = {"saved": len(items), "total": len(merged)}
    store.write_jsonl(target, merged)
    show(summary)
    return 0


def stats(root, _args):
    data = store.load(root)
    show(report.stats(data["signals"], report.report_period(data["profile"])))
    return 0


def _stop_if(broken):
    if broken:
        raise store.StoreError("исправьте записи: %s" % "; ".join(broken))


def compare(root, _args):
    data = store.load(root)
    _stop_if(rivals.list_problems(data["profile"]))
    show(rivals.summary(data))
    return 0


def find(root, args):
    theme, text = (args.theme or "").lower(), (args.text or "").lower()
    found = [s for s in store.load(root)["signals"]
             if (not theme or theme in [str(t).lower() for t in s.get("themes") or []])
             and (not text or text in s["summary"].lower())]
    fields = ("signal_id", "source", "subject", "published_at", "evidence_class", "relevance", "summary",
              "verification")
    show([{f: s.get(f) for f in fields} for s in found])
    return 0


def score(root, _args):
    data = store.load(root)
    fields = ("opportunity_id", "mode", "title", "status", "score", "confidence", "factors", "caps",
              "independent_customers", "target_customers", "independent_sources", "decision")
    ranked = scoring.rank(data["opportunities"], data["signals"], data["experiments"])
    show([{f: item[f] for f in fields} for item in ranked])
    return 0


def recheck(root, args):
    """Без файла показать, что сверить. С файлом записать итоги сверки."""
    data = store.load(root)
    _stop_if(records.damaged(data))
    if not args.results:
        show(verify.pending(data))
        return 0
    results = store.read_jsonl(args.results)
    signals = verify.apply(data["signals"], results, date.today().isoformat())
    store.write_jsonl(root / "signals.jsonl", signals)
    counts = {name: sum(1 for r in results if r["result"] == name) for name in rules.VERIFY_RESULTS}
    show({**counts, "left": len(verify.pending({**data, "signals": signals}))})
    return 0


def watermarks(root, _args):
    show(records.watermarks(store.load(root)["coverage"]))
    return 0


def check(root, _args):
    found = records.problems(store.load(root))
    show({"ok": not found, "problems": found})
    return 1 if found else 0


def make_report(root, args):
    day = check_date(args.date, "date")
    path = root / "runs" / day / "report.html"
    data = store.load(root)
    _stop_if(rivals.list_problems(data["profile"]) + records.damaged(data))
    store.write_text(path, report.render(data, day, args.lead))
    show({"report": str(path)})
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="research/product-research", help="папка исследования в проекте")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("init")
    start.add_argument("--name", required=True)
    start.add_argument("--kind", required=True, choices=("product", "market"))
    start.set_defaults(run=init)
    adding = commands.add_parser("add")
    adding.add_argument("collection", choices=store.COLLECTIONS)
    adding.add_argument("file", help="JSONL, одна запись на строку")
    adding.set_defaults(run=add)
    finding = commands.add_parser("find")
    finding.add_argument("--theme")
    finding.add_argument("--text")
    finding.set_defaults(run=find)
    for name, handler in (("stats", stats), ("rivals", compare), ("score", score), ("watermarks", watermarks), ("check", check)):
        commands.add_parser(name).set_defaults(run=handler)
    checking = commands.add_parser("verify")
    checking.add_argument("--results", help="JSONL: signal_id, result (confirmed, wrong, gone), note")
    checking.set_defaults(run=recheck)
    reporting = commands.add_parser("report")
    reporting.add_argument("--date", default=date.today().isoformat())
    reporting.add_argument("--lead", default="", help="главный вывод одной-двумя фразами, встанет в начало")
    reporting.set_defaults(run=make_report)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        with store.locked(args.root):
            return args.run(Path(args.root), args)
    except (ValueError, OSError) as error:
        print("Ошибка: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
