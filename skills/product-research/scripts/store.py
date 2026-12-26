"""Файлы исследования в папке продукта."""
from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: параллельный сбор там не поддерживается
    fcntl = None

COLLECTIONS = ("signals", "opportunities", "experiments", "coverage")
STORED_FIELDS = {
    "signals": ("signal_id", "source", "evidence_class", "relevance", "summary", "checked_at"),
    "opportunities": ("opportunity_id", "mode", "title", "decision"),
    "experiments": ("experiment_id", "opportunity_id", "result", "date"),
    "coverage": ("source", "pass", "status", "period_from", "period_to", "checked_at"),
}


class StoreError(ValueError):
    """Проблема с файлами исследования."""


def read_jsonl(path):
    try:
        lines = Path(path).read_text(encoding="utf-8-sig").split("\n")
    except (OSError, UnicodeDecodeError) as error:
        raise StoreError("не удалось прочитать %s: %s" % (path, error)) from error
    return [_parse(line, number) for number, line in enumerate(lines, 1) if line.strip()]


def _parse(line, number):
    try:
        value = json.loads(line)
    except json.JSONDecodeError as error:
        raise StoreError("строка %d: некорректный JSON (%s)" % (number, error.msg)) from error
    if not isinstance(value, dict):
        raise StoreError("строка %d: нужен JSON-объект" % number)
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError as error:
        raise StoreError("строка %d: повреждённый символ в тексте" % number) from error
    return value


@contextmanager
def locked(root):
    """Не дать параллельным запускам затереть записи друг друга."""
    root = Path(root)
    if fcntl is None or not root.is_dir():
        yield
        return
    with open(str(root / ".lock"), "w", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def write_text(path, text):
    """Записать через временный файл, чтобы сбой не испортил базу."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def write_jsonl(path, items):
    write_text(path, "".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items))


def _load_collection(root, name):
    path = root / (name + ".jsonl")
    items = read_jsonl(path)
    for number, item in enumerate(items, 1):
        broken = [f for f in STORED_FIELDS[name] if not isinstance(item.get(f), str)]
        if broken:
            raise StoreError("%s, запись %d: нет полей %s" % (path.name, number, ", ".join(broken)))
    return items


def load(root):
    root = Path(root)
    if not (root / "profile.json").exists():
        raise StoreError("в %s нет исследования, сначала выполните init" % root)
    try:
        profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise StoreError("profile.json: %s" % error) from error
    if not isinstance(profile, dict):
        raise StoreError("profile.json: нужен JSON-объект")
    data = {name: _load_collection(root, name) for name in COLLECTIONS}
    plan = root / "plan.md"
    return {"profile": profile, "plan": plan.read_text(encoding="utf-8") if plan.exists() else "", **data}
