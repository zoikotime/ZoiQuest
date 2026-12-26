"""The rule catalogue and how a rule's outcome is counted.

Each rule looks at its subjects (addresses, or the site) and records, for each one, passed, an
error, a warning or not checked with a reason; addresses it does not apply to are counted apart.
So for every rule: subjects = passed + errors + warnings + not checked.

- error: the stored evidence shows the problem directly.
- warning: a likely problem, or one that depends on intent or conditions the crawl cannot see.
- not checked: nothing can be said; never counted as passed.

A rule's state follows from its counts, never the other way round:
- issues: at least one error or warning.
- passed: nothing found, and every subject was checked (for a rule across the whole site, the
  crawl's coverage was also complete).
- incomplete: nothing found among what was checked, but something was not checked, or the crawl
  did not reach the whole site. A rule that looked at pages the crawl read and found nothing on
  them to judge, while the only subjects left had no page to look at (not read, or the stored copy
  is gone), is incomplete too.
- not_checked: there were subjects and none could be judged: no page it needed was read, or the
  pages it read lacked what it needs (complete coverage, or evidence an older extractor did not
  record).
- not_applicable: the rule applied to nothing in this crawl.

Severity is fixed per rule (critical, high, medium, low), with one stated exception: a rule may
name a higher severity for the home page. It is never computed into a score.

Each count is also tracked by its subject (a page's address, a resource's address, or the site's
key), so a later crawl can tell whether a finding that disappeared was checked again and passed
(resolved), or was not checked, or no longer applies. Rules name the subject with Evaluation.at
before counting it; the walking helpers do this for them. A count without a subject is not
tracked, and an untracked subject is never taken as resolved.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from app.checks.context import PAGE_NOT_READ, Address, CrawlContext

# 3: links.sitemap_only added; index.noindex is low (critical on the home page still);
# index.noindex_conflict no longer reports sitemap listing (sitemap.entry_noindex does); robots.txt
# and sitemaps named as addresses are not pages; site-wide rules use reviewed coverage.
# 4: links.deep_page, links.nofollow_internal, content.thin, content.near_duplicate and
# content.readability added.
# 5: index.robots_blocked_linked and sitemap.entry_blocked leave out addresses blocked only by rules
# that block the whole site, which index.robots_disallow_all reports once.
# 6: JavaScript rules from rendered pages (javascript.*), and links.broken_external, images.broken
# and images.large_file from the link and image checks. Internal links found only after rendering
# count as links in the link rules.
# 7: content.readability judges running text only, not headings, dates and short list items; the
# JavaScript rules leave a crawl made before pages were rendered not checked as not recorded.
# 8: a page that an immediate meta refresh sends elsewhere is a redirect, not a page: the rules about
# its title, description, language, viewport, social tags, headings, canonical and text leave it out;
# the JavaScript comparison rules leave out a page whose render navigated elsewhere.
# 9: an address that answered 429 (too many requests), or a redirect that ended at one, is not checked
# by the rules that judge whether an address works (broken internal links, sitemap entries, redirect,
# canonical and hreflang targets): the server limited the crawl, so whether it works is not known.
# links.to_redirect reports a link to a redirect that ended at one, since the broken-link rule no
# longer does.
# images.alt_missing leaves an <img> without an address to images.no_src (a script fills in both).
# content.thin and content.near_duplicate count words as word processors do: each run of characters
# between spaces that holds a letter or digit (a web address or a hyphenated word is one word), and
# main text is read up to its first 10,000 such words.
# 10: a rule that found nothing to judge on the pages it read, while the only addresses left were
# not read, is incomplete instead of not checked (its outcomes and findings do not change); the
# new rule "No structured data", about the site as a whole.
RULESET_VERSION = "10"
SEVERITY_ORDER = ("critical", "high", "medium", "low")
EVIDENCE_MAX_CHARS = 16_000
SAMPLE_LIMIT = 50
COUNTS = ("addresses", "site", "resources")
TEXT_LIMIT = 300


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    title: str
    severity: str
    site_wide: bool  # its result depends on seeing every page, such as duplicates across pages
    why: str
    detection: str
    fix: str
    limits: str
    evaluate: Callable[[CrawlContext, "Evaluation"], None] = field(compare=False, repr=False)
    home_severity: str | None = None  # a higher severity when the subject is the home page
    # What the rule counts: the crawl's addresses (each once, as a subject or not applicable), the
    # site as a whole, or the site's files (robots.txt and sitemaps).
    counts: str = "addresses"
    # Rule set versions in which what the rule reports changed. A finding of a run of an earlier
    # rule set is then not compared with this one as if the site had changed (app.checks.changes).
    revised: tuple[str, ...] = ()


RULES: dict[str, Rule] = {}


def rule(**meta) -> Callable:
    """Registers a rule function with its description."""

    def register(function: Callable[[CrawlContext, "Evaluation"], None]) -> Callable:
        definition = Rule(evaluate=function, **meta)
        if definition.id in RULES:
            raise ValueError(f"Rule {definition.id} is defined twice.")
        if definition.severity not in SEVERITY_ORDER:
            raise ValueError(f"Rule {definition.id} has an unknown severity.")
        if definition.counts not in COUNTS:
            raise ValueError(f"Rule {definition.id} counts something unknown.")
        if definition.home_severity is not None and SEVERITY_ORDER.index(
            definition.home_severity
        ) >= SEVERITY_ORDER.index(definition.severity):
            raise ValueError(f"Rule {definition.id}: the home page severity must be higher.")
        RULES[definition.id] = definition
        return function

    return register


@dataclass
class Finding:
    kind: str  # error or warning
    subject: str  # page, group, site or resource (robots.txt or a sitemap file)
    key: str  # what makes it the same finding in another crawl: an address, a value, or "site"
    evidence: dict
    crawl_url_id: int | None = None
    url: str | None = None
    severity: str = ""
    fingerprint: str = ""
    members: tuple[str, ...] = ()  # a group finding's page addresses, all of them


class Evaluation:
    """One rule's counts and findings for one crawl."""

    def __init__(self, definition: Rule) -> None:
        self.rule = definition
        self.passed = 0
        self.errors = 0
        self.warnings = 0
        self.not_checked = 0
        self.not_applicable = 0
        self.not_checked_reasons: Counter[str] = Counter()
        self.not_applicable_reasons: Counter[str] = Counter()
        self.findings: list[Finding] = []
        # (subject, key) -> (outcome, reason): passed, not_checked, not_applicable or reported.
        self.outcomes: dict[tuple[str, str], tuple[str, str | None]] = {}
        self.current: tuple[str, str] | None = None
        # Pages the crawl read that the rule looked at and found nothing on to judge (evaluate).
        self.looked_at = 0

    def at(self, subject: str, key: str) -> None:
        """The subject the next count is about (a page's address, a resource's, or a site key)."""
        self.current = (subject, key)

    def clear(self) -> None:
        self.current = None

    def _track(self, outcome: str, reason: str | None, count: int) -> None:
        if self.current is not None and count == 1:
            self.outcomes[self.current] = (outcome, reason)
        self.current = None

    @property
    def subjects(self) -> int:
        return self.passed + self.errors + self.warnings + self.not_checked

    def pass_(self, count: int = 1) -> None:
        self.passed += count
        self._track("passed", None, count)

    def skip(self, reason: str, count: int = 1) -> None:
        """Not checked: nothing can be said about these subjects."""
        self.not_checked += count
        self.not_checked_reasons[reason] += count
        self._track("not_checked", reason, count)

    def exclude(self, reason: str, count: int = 1) -> None:
        """Not applicable: the rule does not apply to these addresses. Not subjects."""
        self.not_applicable += count
        self.not_applicable_reasons[reason] += count
        self._track("not_applicable", reason, count)

    def classified(self, kind: str, reason: str | None) -> None:
        """Counts an address the context classified as not checked or not applicable."""
        if kind == "not_checked":
            self.skip(reason or "unknown")
        else:
            self.exclude(reason or "unknown")

    def error(self, finding: Finding, subjects: int = 1, *, home: bool = False, members=()) -> None:
        self._add(finding, "error", subjects, home, members)

    def warning(self, finding: Finding, subjects: int = 1, *, home: bool = False, members=()) -> None:
        self._add(finding, "warning", subjects, home, members)

    def _add(self, finding: Finding, kind: str, subjects: int, home: bool, members) -> None:
        """members: the page addresses a group finding counts, one subject each."""
        if subjects < 1:
            raise ValueError("A finding covers at least one subject.")
        if finding.subject == "group":
            if len(members) != subjects:
                raise ValueError("A group finding names each page it counts.")
            finding.members = tuple(members)
            for url in members:
                self.outcomes[("page", url)] = ("reported", None)
            self.outcomes[("group", finding.key)] = ("group", None)
        else:
            self.outcomes[(finding.subject, finding.key)] = ("reported", None)
        self.current = None
        finding.kind = kind
        finding.severity = (self.rule.home_severity if home else None) or self.rule.severity
        finding.fingerprint = fingerprint(self.rule.id, finding.subject, finding.key)
        finding.evidence = cap_evidence(finding.evidence)
        if kind == "error":
            self.errors += subjects
        else:
            self.warnings += subjects
        self.findings.append(finding)

    def _found_nothing_to_judge(self) -> bool:
        """Every page the rule looked at had nothing for it to judge, and only addresses with no
        page to look at were left: it was checked where it could be. An address that answered with
        an error, a redirect or a file is not a page it looked at."""
        unread = sum(self.not_checked_reasons[reason] for reason in PAGE_NOT_READ)
        return self.looked_at > 0 and unread == self.not_checked

    def state(self, coverage_complete: bool) -> str:
        if self.errors or self.warnings:
            return "issues"
        if self.subjects == 0:
            return "not_applicable"
        if self.not_checked == self.subjects and not self._found_nothing_to_judge():
            return "not_checked"
        if self.not_checked or (self.rule.site_wide and not coverage_complete):
            return "incomplete"
        return "passed"


def page_finding(address: Address, evidence: dict) -> Finding:
    return Finding(
        kind="",
        subject="page",
        key=address.url,
        evidence=evidence,
        crawl_url_id=address.id,
        url=address.url,
    )


def site_finding(context_key: str, evidence: dict, url: str | None = None) -> Finding:
    return Finding(kind="", subject="site", key=context_key, evidence=evidence, url=url)


def resource_finding(url: str, evidence: dict) -> Finding:
    return Finding(kind="", subject="resource", key=url, evidence=evidence, url=url)


def fingerprint(rule_id: str, subject: str, key: str) -> str:
    return hashlib.sha256(f"{rule_id}\x1f{subject}\x1f{key}".encode()).hexdigest()


def short(value: str | None, limit: int = TEXT_LIMIT) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def sample(items: list, limit: int = SAMPLE_LIMIT) -> dict:
    """Up to `limit` items and the true total, so a shortened list never hides how many there were."""
    return {"items": items[:limit], "total": len(items)}


def cap_evidence(evidence: dict) -> dict:
    """Evidence is kept small: long lists are shortened (their totals are kept) until it fits."""
    if len(json.dumps(evidence, default=str)) <= EVIDENCE_MAX_CHARS:
        return evidence
    capped = json.loads(json.dumps(evidence, default=str))
    for limit in (20, 5, 1):
        for value in capped.values():
            if isinstance(value, dict) and isinstance(value.get("items"), list):
                value["items"] = value["items"][:limit]
        if len(json.dumps(capped)) <= EVIDENCE_MAX_CHARS:
            capped["shortened"] = True
            return capped
    raise ValueError("Evidence is too large even when shortened.")


def note_for(definition: Rule, context: CrawlContext) -> str | None:
    if definition.site_wide and not context.coverage_complete:
        reason = context.coverage_reason or "unknown"
        return (
            f"The crawl's coverage is {context.coverage or 'unknown'} ({reason}): pages it did not reach "
            "could not be compared, so this result covers only the pages it read."
        )
    return None


def evaluate(context: CrawlContext, rules: dict[str, Rule] | None = None) -> list[Evaluation]:
    read = {a.url for a in context.addresses if context.classify(a).kind == "page"}
    results = []
    for definition in (rules or RULES).values():
        evaluation = Evaluation(definition)
        definition.evaluate(context, evaluation)
        evaluation.looked_at = sum(
            1
            for (subject, key), (outcome, _reason) in evaluation.outcomes.items()
            if subject == "page" and outcome == "not_applicable" and key in read
        )
        seen = Counter(f.fingerprint for f in evaluation.findings)
        repeated = [key for key, count in seen.items() if count > 1]
        if repeated:
            raise ValueError(f"Rule {definition.id} reported the same finding twice.")
        results.append(evaluation)
    return results
