"""robots.txt parsing and matching."""

import random
import re
import time

from app.crawling import robots

SAMPLE = """
# comment
Disallow: /ignored-before-any-group

User-agent: *
Disallow: /

User-agent: OtherBot
User-agent: ZoiQuestBot/1.0
Allow: /
Disallow: /private/
Allow: /private/public-page
Disallow: /*.pdf$
Disallow: /search*q=
Crawl-delay: 2

Sitemap: https://example.com/sitemap.xml
sitemap: /relative-sitemap.xml
"""


def test_own_group_wins_over_star():
    rules = robots.parse(SAMPLE)
    assert rules.group == "zoiquestbot"
    assert rules.allows("/")
    assert rules.allows("/about")


def test_longest_match_and_allow_wins_a_tie():
    rules = robots.parse(SAMPLE)
    assert not rules.allows("/private/stock")
    assert rules.allows("/private/public-page")
    tie = robots.parse("User-agent: *\nDisallow: /page\nAllow: /page\n")
    assert tie.allows("/page")


def test_wildcards_and_end_anchor():
    rules = robots.parse(SAMPLE)
    assert not rules.allows("/files/catalogue.pdf")
    assert rules.allows("/files/catalogue.pdf?download=1")
    assert rules.allows("/files/catalogue.pdfx")
    assert not rules.allows("/search?page=2&q=tea")
    assert rules.allows("/search?page=2")


def _regex_matcher(pattern: str) -> re.Pattern[str]:
    """How patterns were matched before: the pieces joined with ".*" into a regular expression."""
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""), re.DOTALL)


def test_patterns_match_as_the_regular_expressions_did():
    # The same answers as the regular expressions, for patterns and addresses made of the characters
    # that matter: wildcards, end anchors (also in the middle, where they are literal), and repeats.
    pick = random.Random(9309)  # noqa: S311 - test inputs, not security
    pattern_chars, path_chars = "ab/*$.", "ab/.$*"
    for _ in range(4000):
        pattern = "".join(pick.choice(pattern_chars) for _ in range(pick.randint(0, 7)))
        path = "".join(pick.choice(path_chars) for _ in range(pick.randint(0, 10)))
        expected = bool(_regex_matcher(pattern).match(path))
        assert robots.PathPattern(pattern).match(path) is expected, (pattern, path)


def test_many_wildcards_on_a_long_address_are_matched_quickly():
    # A regular expression backtracks on a pattern like this one: a single address that nearly
    # matches took over 30 seconds, so one line of a site's robots.txt or TDMRep file could stall a
    # crawl or its checks. The matcher looks for each piece once, from left to right.
    rules = robots.parse("User-agent: *\nDisallow: /*a*a*a*a*a$\n")
    near_miss, blocked = "/" + "a" * 200 + "b", "/" + "a" * 200
    started = time.perf_counter()
    for _ in range(200):
        assert rules.allows(near_miss)
        assert not rules.allows(blocked)
    assert time.perf_counter() - started < 1.0


def test_an_end_anchor_means_the_end_of_the_address():
    # A path ending in an encoded line break does not end with ".pdf". The regular expressions
    # matched it, because "$" also matches before a final line break.
    rules = robots.parse("User-agent: *\nDisallow: /*.pdf$\n")
    assert not rules.allows("/files/a.pdf")
    assert rules.allows("/files/a.pdf%0A")
    assert _regex_matcher("/*.pdf$").match(robots.path_key("/files/a.pdf%0A"))


def test_delay_sitemaps_and_comments():
    rules = robots.parse(SAMPLE)
    assert rules.crawl_delay == 2
    assert rules.sitemaps == ["https://example.com/sitemap.xml", "/relative-sitemap.xml"]
    assert "/ignored-before-any-group" not in rules.summary()["disallow"]


def test_star_group_when_not_named():
    rules = robots.parse("User-agent: *\nDisallow: /admin\n")
    assert rules.group == "*"
    assert not rules.allows("/admin/users")
    assert rules.allows("/administration") is False  # a prefix match, as the standard says
    assert rules.allows("/shop")


def test_groups_with_the_same_name_are_merged():
    rules = robots.parse("User-agent: zoiquestbot\nDisallow: /a\n\nUser-agent: ZOIQUESTBOT\nDisallow: /b\n")
    assert not rules.allows("/a") and not rules.allows("/b")


def test_no_rules_allows_everything_and_robots_txt_is_always_allowed():
    assert robots.parse("").allows("/anything")
    assert robots.parse("User-agent: *\nDisallow:\n").allows("/anything")
    everything = robots.parse("User-agent: *\nDisallow: /\n")
    assert not everything.allows("/")
    assert everything.allows("/robots.txt")
    assert not robots.disallow_all().allows("/x")


def test_percent_encoding_is_compared_decoded():
    rules = robots.parse("User-agent: *\nDisallow: /caf%C3%A9\n")
    assert not rules.allows("/café/menu")
    assert not rules.allows("/caf%C3%A9/menu")


def test_bad_crawl_delay_is_ignored_and_size_is_limited():
    assert robots.parse("User-agent: *\nCrawl-delay: soon\n").crawl_delay is None
    huge = "User-agent: *\n" + "Allow: /ok\n" * 100_000 + "Disallow: /late\n"
    assert robots.parse(huge).allows("/late")  # beyond the first 500 KiB, so not read


# Search engine crawlers (RFC 9309): the same parser, asked for another product token.

SEARCH = """
User-agent: *
Disallow: /

User-agent: Googlebot
Disallow: /checkout
Allow: /checkout/help

User-agent: Googlebot-Image
Disallow: /

User-agent: googlebot
Disallow: /cart$

User-agent: Bingbot
User-agent: DuckDuckBot
Disallow: /search
Allow: /search/about
"""


def test_a_crawler_named_in_a_group_uses_only_that_group():
    google = robots.parse(SEARCH, product="googlebot")
    assert google.group == "googlebot"
    assert google.allows("/")  # the "*" group's Disallow: / does not apply to a named crawler
    assert not google.allows("/checkout/pay")
    assert google.allows("/checkout/help/faq")  # the longer Allow wins


def test_groups_for_the_same_crawler_are_merged_and_names_ignore_case():
    google = robots.parse(SEARCH, product="GoogleBot")
    assert not google.allows("/cart")  # from the second "googlebot" group
    assert google.allows("/cart/items")  # "$" anchors the end: only /cart itself is blocked
    assert not google.allows("/checkout")


def test_a_longer_crawler_name_is_a_different_crawler():
    # Googlebot-Image has its own group; it does not apply to Googlebot, nor the reverse.
    assert not robots.parse(SEARCH, product="googlebot-image").allows("/products")
    assert robots.parse(SEARCH, product="googlebot").allows("/products")


def test_a_group_can_name_several_crawlers():
    for product in ("bingbot", "duckduckbot"):
        rules = robots.parse(SEARCH, product=product)
        assert rules.group == product
        assert not rules.allows("/search?q=tea") and rules.allows("/search/about")
        assert rules.allows("/checkout")  # Googlebot's rules are not theirs


def test_a_crawler_without_a_group_falls_back_to_star():
    other = robots.parse(SEARCH, product="yandexbot")
    assert other.group == "*"
    assert not other.allows("/")
    nothing = robots.parse("User-agent: Googlebot\nDisallow: /\n", product="bingbot")
    assert nothing.group == "none" and nothing.allows("/")  # no group for it and no "*": all allowed


def test_allow_and_disallow_precedence_for_search_crawlers():
    text = (
        "User-agent: Googlebot\n"
        "Disallow: /shop\n"
        "Allow: /shop/\n"  # longer: wins for /shop/...
        "Disallow: /shop/*.json\n"  # longer still: wins for JSON files
        "Allow: /page\n"
        "Disallow: /page\n"  # equally long: Allow wins
        "Disallow:\n"  # an empty Disallow allows nothing more and blocks nothing
    )
    rules = robots.parse(text, product="googlebot")
    assert not rules.allows("/shop")
    assert rules.allows("/shop/tea")
    assert not rules.allows("/shop/tea.json")
    assert rules.allows("/page")
    assert rules.allows("/elsewhere")


def test_an_empty_group_for_a_crawler_allows_everything_even_when_star_blocks_all():
    text = "User-agent: *\nDisallow: /\n\nUser-agent: Googlebot\nDisallow:\n"
    assert robots.parse(text, product="googlebot").allows("/anything")
    assert not robots.parse(text, product="bingbot").allows("/anything")


# Long robots.txt files: some sites list hundreds of rules, and a crawl asks about every address it
# finds, so each answer must not try every rule.


def _deciding_by_trying_every_rule(rules: robots.RobotsRules, path: str) -> robots.Rule | None:
    """The deciding rule as the standard defines it: every rule tried in order, the longest match
    winning and Allow winning a tie (the first equally long Disallow, the last equally long Allow)."""
    if path == "/robots.txt" or path.startswith("/robots.txt?"):
        return None
    target = robots.path_key(path)
    best = None
    for rule in rules.rules:
        if rule.regex.match(target) and (
            best is None or rule.length > best.length or (rule.length == best.length and rule.allow)
        ):
            best = rule
    return best


def test_a_long_robots_txt_tries_only_the_rules_that_could_match(monkeypatch):
    # Seven hundred rules, as on a documentation site that blocks old versions one by one: an
    # address is compared with the few rules whose fixed start it has, not with all of them.
    text = "User-agent: *\n" + "".join(f"Disallow: /en/1.{n}/\n" for n in range(700)) + "Disallow: /*.json$\n"
    rules = robots.parse(text)
    tried = []
    match = robots.PathPattern.match

    def counted(self, value):
        tried.append(self.pattern)
        return match(self, value)

    monkeypatch.setattr(robots.PathPattern, "match", counted)
    assert not rules.allows("/en/1.8/topics/")
    assert rules.allows("/en/5.1/topics/")
    assert not rules.allows("/en/5.1/data.json")
    assert len(tried) <= 3 * 4, tried


def test_the_deciding_rule_is_the_one_found_by_trying_every_rule():
    # The same rule, not only the same answer: findings quote the rule that decided.
    pick = random.Random(1979)  # noqa: S311 - test inputs, not security
    chars = "ab/*$.%"
    for _ in range(600):
        lines = []
        for _ in range(pick.randint(0, 40)):
            pattern = "/" + "".join(pick.choice(chars) for _ in range(pick.randint(0, 12)))
            lines.append(f"{pick.choice(('Allow', 'Disallow'))}: {pattern}")
        rules = robots.parse("User-agent: *\n" + "\n".join(lines))
        for _ in range(25):
            path = "/" + "".join(pick.choice("ab/.$*%") for _ in range(pick.randint(0, 24)))
            assert rules.deciding(path) is _deciding_by_trying_every_rule(rules, path), (lines, path)
    for path in ("/robots.txt", "/robots.txt?x=1", "/", "/a" * 30):
        rules = robots.parse("User-agent: *\nDisallow: /\nAllow: /a\nAllow: /a$\n")
        assert rules.deciding(path) is _deciding_by_trying_every_rule(rules, path)


def test_rules_added_after_a_question_are_still_used():
    rules = robots.parse("User-agent: *\nDisallow: /a\n")
    assert rules.allows("/b")
    rules.rules.append(robots._rule(False, "/b"))
    assert not rules.allows("/b")
    rules.rules = [robots._rule(False, "/c")]
    assert rules.allows("/a") and not rules.allows("/c")
