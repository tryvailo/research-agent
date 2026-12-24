import pytest

from robots import allowed

ROBOTS = """
User-agent: BadBot
Disallow: /

User-agent: Googlebot
User-agent: *
Disallow: /*/rss/*   # комментарий
Disallow: /search
Allow: /search/about$
Disallow:
"""


@pytest.mark.parametrize("agent,path,expected", [
    ("research-client", "/us/rss/reviews/json", False),
    ("research-client", "/us/app/1?see-all=reviews", True),
    ("research-client", "/search?term=x", False),
    ("research-client", "/search/about", True),
    ("research-client", "/search/about/more", False),
    ("badbot/1.0", "/anything", False),
])
def test_wildcards_and_longest_rule(agent, path, expected):
    assert allowed(ROBOTS, agent, "https://site.example" + path) is expected


def test_no_rules_means_allowed():
    assert allowed("", "research-client", "https://site.example/x")
