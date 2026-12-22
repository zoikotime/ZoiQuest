"""robots.txt rules, following RFC 9309.

- The group naming ZoiQuestBot applies; otherwise the "*" group; otherwise everything is allowed.
- The longest matching rule wins; when an Allow and a Disallow rule are equally long, Allow wins.
- "*" matches any characters and a final "$" anchors the end of the address.
- Only the first 500 KiB are read. /robots.txt itself is always allowed.

What happens when robots.txt cannot be read is decided by the crawler: a 4xx answer means no
rules, while a server error, timeout or unusable redirect means nothing may be crawled.
"""

import re
from contextlib import suppress
from dataclasses import dataclass, field
from urllib.parse import unquote

PRODUCT_TOKEN = "zoiquestbot"  # noqa: S105 - the robots.txt name, not a secret
MAX_BYTES = 512_000
_LINE = re.compile(r"^\s*([A-Za-z-]+)\s*:\s*(.*?)\s*$")


@dataclass(frozen=True)
class Rule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]

    @property
    def length(self) -> int:
        return len(self.pattern)


@dataclass
class RobotsRules:
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: float | None = None
    sitemaps: list[str] = field(default_factory=list)
    group: str = "none"  # which group applied: "zoiquestbot", "*" or "none"

    def allows(self, path: str) -> bool:
        """path is the address path with its query, starting with "/"."""
        best = self.deciding(path)
        return best is None or best.allow

    def deciding(self, path: str) -> Rule | None:
        """The rule that decides the path: the longest match, Allow on a tie; None when no rule
        matches (or the path is /robots.txt itself), which allows it."""
        if path == "/robots.txt" or path.startswith("/robots.txt?"):
            return None
        target = _normalize(path)
        best: Rule | None = None
        for rule in self.rules:
            if rule.regex.match(target) and (
                best is None or rule.length > best.length or (rule.length == best.length and rule.allow)
            ):
                best = rule
        return best

    def summary(self) -> dict:
        return {
            "group": self.group,
            "allow": [r.pattern for r in self.rules if r.allow][:50],
            "disallow": [r.pattern for r in self.rules if not r.allow][:50],
            "crawlDelay": self.crawl_delay,
            "sitemaps": self.sitemaps[:50],
        }


def allow_all() -> RobotsRules:
    return RobotsRules()


def disallow_all() -> RobotsRules:
    return RobotsRules(rules=[_rule(False, "/")], group="unreachable")


def _normalize(value: str) -> str:
    # Compare decoded characters, so /caf%C3%A9 and /café match the same rule.
    return unquote(value, errors="replace")


def pattern_regex(pattern: str) -> re.Pattern[str]:
    """A robots.txt path pattern as a regular expression, for addresses normalized by path_key():
    "*" matches any characters, a final "$" anchors the end, and otherwise the pattern matches every
    address that starts with it. Also used for TDMRep locations, which follow the same syntax."""
    pattern = _normalize(pattern)
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""), re.DOTALL)


def path_key(path: str) -> str:
    """The address path (with its query) as patterns compare it."""
    return _normalize(path)


def _rule(allow: bool, pattern: str) -> Rule:
    return Rule(allow=allow, pattern=_normalize(pattern), regex=pattern_regex(pattern))


def parse(text: str, product: str = PRODUCT_TOKEN) -> RobotsRules:
    text = text.encode("utf-8", errors="replace")[:MAX_BYTES].decode("utf-8", errors="ignore")
    groups: list[tuple[set[str], list[Rule], list[float]]] = []
    sitemaps: list[str] = []
    agents: set[str] | None = None  # agents of the group being read
    in_rules = False

    for raw in text.splitlines():
        line = raw.split("#", 1)[0]
        match = _LINE.match(line)
        if not match:
            continue
        key, value = match.group(1).lower(), match.group(2)
        if key == "sitemap":
            if value:
                sitemaps.append(value)
            continue
        if key == "user-agent":
            if agents is None or in_rules:
                agents = set()
                groups.append((agents, [], []))
                in_rules = False
            agents.add(value.split("/")[0].strip().lower())
            continue
        if agents is None:
            continue  # rules before any user-agent line belong to no group
        in_rules = True
        rules, delays = groups[-1][1], groups[-1][2]
        if key in ("allow", "disallow") and value:
            rules.append(_rule(key == "allow", value if value.startswith(("/", "*")) else "/" + value))
        elif key == "crawl-delay":
            with suppress(ValueError):
                delays.append(max(float(value), 0.0))

    for wanted in (product.lower(), "*"):
        chosen = [g for g in groups if wanted in g[0]]
        if chosen:
            rules = [r for g in chosen for r in g[1]]
            delays = [d for g in chosen for d in g[2]]
            return RobotsRules(
                rules=rules, crawl_delay=max(delays) if delays else None, sitemaps=sitemaps, group=wanted
            )
    return RobotsRules(sitemaps=sitemaps)
