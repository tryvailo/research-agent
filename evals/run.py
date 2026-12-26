#!/usr/bin/env python3
"""Запуск проверочных заданий. Каждый прогон - настоящий платный запуск Claude.

python3 evals/run.py --out /tmp/evals                         все задания, текущая версия
python3 evals/run.py --out /tmp/evals --case trusted-base --compare main --times 3
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path("skills") / "product-research"
TOOLS = "Read,Glob,Grep,Skill,Write,Edit,Bash(python3:*),Bash(ls:*),Bash(cat:*),Bash(mkdir:*),Bash(git:*)"
TIMEOUT = 900


def prompt_of(case):
    text = (case / "prompt.md").read_text(encoding="utf-8").split("---", 2)[2]
    return text.split("Input files:")[0].strip()


def old_version(ref, out):
    """Достать навык из другой версии репозитория, не переключая ветку."""
    target = out / "_compare"
    target.mkdir(parents=True, exist_ok=True)
    archive = target / "skill.tar"
    subprocess.run(["git", "-C", str(ROOT), "archive", "-o", str(archive), ref, str(SKILL)], check=True)
    with tarfile.open(archive) as packed:
        packed.extractall(target)
    return target / SKILL


def run_case(case, skill, place, model):
    if place.exists():
        raise SystemExit("папка уже есть, укажите новую --out: %s" % place)
    shutil.copytree(case / "files", place)
    shutil.copytree(skill, place / ".claude" / "skills" / "product-research", ignore=shutil.ignore_patterns("__pycache__"))
    command = ["claude", "-p", "Используй навык product-research. " + prompt_of(case), "--model", model,
               "--output-format", "json", "--setting-sources", "project", "--strict-mcp-config",
               "--permission-mode", "acceptEdits", "--allowedTools", TOOLS, "--disallowedTools", "WebFetch,WebSearch,Agent,Task"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    try:
        done = subprocess.run(command, cwd=str(place), env=env, capture_output=True, text=True, timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL)
        (place / "_run.json").write_text(done.stdout or done.stderr, encoding="utf-8")
        result = json.loads(done.stdout)
    except (subprocess.TimeoutExpired, ValueError) as error:
        return {"ok": False, "cost": 0, "why": type(error).__name__}
    failed = bool(result.get("is_error"))
    return {"ok": not failed and (place / "answer.md").exists(), "cost": result.get("total_cost_usd") or 0,
            "why": str(result.get("result"))[:120] if failed else ""}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--case", action="append", help="имя задания, можно несколько раз")
    parser.add_argument("--compare", metavar="REF", help="сравнить с другой версией, например main")
    parser.add_argument("--times", type=int, default=1)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    cases = {p.parent.name: p.parent for p in sorted((ROOT / "evals").glob("*/prompt.md"))}
    unknown = set(args.case or []) - set(cases)
    if unknown:
        parser.error("нет заданий: %s" % ", ".join(sorted(unknown)))
    out = args.out.resolve()
    skills = {"new": ROOT / SKILL, **({"old": old_version(args.compare, out)} if args.compare else {})}
    jobs = [(name, version, number) for name in args.case or cases for version in skills for number in range(1, args.times + 1)]
    print("Платных прогонов: %d" % len(jobs), flush=True)
    total = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        work = lambda j: run_case(cases[j[0]], skills[j[1]], out / j[0] / ("%s-%d" % j[1:]), args.model)
        for (name, version, number), result in zip(jobs, pool.map(work, jobs)):
            total += result["cost"]
            print("%s %s-%d: %s $%.2f %s" % (name, version, number, "есть ответ" if result["ok"] else "СБОЙ", result["cost"], result["why"]), flush=True)
    print("Всего $%.2f. Сверьте answer.md с evals/ИМЯ/graders" % total)


if __name__ == "__main__":
    sys.exit(main())
