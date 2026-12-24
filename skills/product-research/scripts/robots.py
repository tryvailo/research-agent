"""Проверка robots.txt с учётом * и $ (RFC 9309). Модуль urllib.robotparser их не понимает."""
from __future__ import annotations

import re
from urllib.parse import urlsplit


def _groups(text):
    groups, agents, rules, collecting = [], [], [], False
    for raw in text.splitlines():
        name, _, value = raw.split("#", 1)[0].partition(":")
        name, value = name.strip().lower(), value.strip()
        if name == "user-agent":
            if not collecting and agents:
                groups, agents, rules = groups + [(agents, rules)], [], []
            agents, collecting = agents + [value.lower()], True
        elif name in ("allow", "disallow") and agents:
            collecting = False
            rules = rules + [(name == "allow", value)] if value else rules
    return groups + [(agents, rules)] if agents else groups


def _matches(pattern, path):
    anchored = pattern.endswith("$")
    body = ".*".join(re.escape(part) for part in pattern.rstrip("$").split("*"))
    return re.match(body + ("$" if anchored else ""), path) is not None


def allowed(robots_text, agent, url):
    """Разрешён ли адрес: побеждает самое длинное правило, при равенстве allow."""
    parts = urlsplit(url)
    path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
    groups = _groups(robots_text)
    named = [rules for agents, rules in groups if any(a != "*" and a in agent.lower() for a in agents)]
    chosen = named or [rules for agents, rules in groups if "*" in agents]
    hits = [(len(pattern), allow) for rules in chosen for allow, pattern in rules if _matches(pattern, path)]
    return max(hits)[1] if hits else True
