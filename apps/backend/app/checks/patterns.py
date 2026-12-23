"""Recurring causes across a crawl's findings: one fix behind many findings.

Worked out when results are read, from a run's page findings (preliminary or final) and the crawl's
read pages; nothing is stored. Each pattern is an inference from counts, labelled as such, and names
the pages and the fact it rests on:

- site_wide: a rule's findings cover at least SITE_WIDE_SHARE of the pages it judged, and at least
  MIN_PAGES pages. Most likely the site's template or a site-wide setting: one change fixes them.
- section: a rule's findings concentrate in one section of the site (the first segment of the
  address, for pages below it): at least MIN_PAGES pages, at least half of the section's read pages,
  and at least SECTION_RATIO times the share of read pages elsewhere. Most likely that section's
  template. A rule with a site-wide pattern has no section patterns.
- shared_value: the same address (an image, a link target, a script), heading or robots.txt rule is
  named in the evidence of at least SHARED_MIN_PAGES pages' findings of one rule. One fix where it
  comes from, often a shared header, footer or template. At most PER_RULE_VALUES per rule, the most
  common first.

A section's share is of its read pages (stored with a 200 answer), which estimates the pages the
rule judged there: rules that apply to some pages only (such as pages with images) judge fewer.
"""

import hashlib
from collections import defaultdict
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

import app.checks.rules  # noqa: F401 - registers the rules
from app.checks.engine import RULES, SEVERITY_ORDER
from app.models import CrawlUrl, PageSnapshot, TechnicalCheckRun, TechnicalFinding, TechnicalRuleResult

SITE_WIDE_SHARE = 0.8
MIN_PAGES = 5
SECTION_RATIO = 3.0
SHARED_MIN_PAGES = 3
PER_RULE_VALUES = 3
EXAMPLES = 5
MAX_PATTERNS = 100
# Evidence lists that name where a page is linked from, not what the finding is about.
NOT_SHARED_FACTS = frozenset({"linkedFrom"})
THING = {
    "images": "image",
    "links": "linked address",
    "javascript": "script",
    "headings": "heading",
}
# Why nearly every page may share an issue. Content rules judge each page's own text, which no one
# change rewrites: there, the likely shared cause is text the crawler does not see.
SITE_WIDE_CAUSE = {
    "content": (
        "When nearly every page has it, check first whether the pages' main text is missing from their "
        "HTML (added later by scripts, or inside elements read as template) before rewriting pages one "
        "by one."
    ),
}
TEMPLATE_CAUSE = (
    "When nearly every page has the same issue, it usually comes from the site's template or a "
    "site-wide setting, so one change there can fix all of them."
)


def section_of(url: str) -> str | None:
    """The first segment of the address's path, for an address below it: /blog/ for /blog/a."""
    parts = urlsplit(url).path.split("/")
    if len(parts) < 3 or not parts[1] or not any(parts[2:]):
        return None
    return f"/{parts[1]}/"


def shared_facts(evidence) -> set[tuple[str, str]]:
    """(kind, value) facts a finding's evidence names: addresses and texts in its lists of items,
    and robots.txt rules that block. Kinds: item or robots_rule."""
    facts: set[tuple[str, str]] = set()
    if isinstance(evidence, dict):
        for name, value in evidence.items():
            if name in NOT_SHARED_FACTS:
                continue
            if name == "items" and isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.strip():
                        facts.add(("item", item))
                    elif isinstance(item, dict):
                        found = item.get("url") or item.get("href")
                        if isinstance(found, str) and found:
                            facts.add(("item", found))
            elif name == "blocked" and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and isinstance(item.get("rule"), str):
                        facts.add(("robots_rule", item["rule"]))
            else:
                facts |= shared_facts(value)
    return facts


def _pattern_id(*parts: str) -> str:
    return hashlib.sha1("\x1f".join(parts).encode(), usedforsecurity=False).hexdigest()[:16]


def _examples(pages: list[tuple[int, str]]) -> list[dict]:
    return [{"crawl_url_id": i, "url": u} for i, u in sorted(pages, key=lambda p: p[1])[:EXAMPLES]]


def patterns(session: Session, run: TechnicalCheckRun, results: list[TechnicalRuleResult]) -> list[dict]:
    rows = session.execute(
        select(
            TechnicalFinding.rule_id,
            TechnicalFinding.crawl_url_id,
            TechnicalFinding.url,
            TechnicalFinding.evidence,
        ).where(
            TechnicalFinding.run_id == run.id,
            TechnicalFinding.organization_id == run.organization_id,
            TechnicalFinding.subject == "page",
        )
    ).all()
    by_rule: dict[str, list] = defaultdict(list)
    for row in rows:
        by_rule[row.rule_id].append(row)
    read_by_section: dict[str | None, int] = defaultdict(int)
    for (url,) in session.execute(
        select(CrawlUrl.url)
        .join(PageSnapshot, PageSnapshot.crawl_url_id == CrawlUrl.id)
        .where(
            PageSnapshot.crawl_id == run.crawl_id,
            PageSnapshot.organization_id == run.organization_id,
            PageSnapshot.http_status == 200,
        )
    ):
        read_by_section[section_of(url)] += 1
    read_total = sum(read_by_section.values())
    result_of = {r.rule_id: r for r in results}

    found: list[dict] = []
    for rule_id, findings in by_rule.items():
        rule, result = RULES.get(rule_id), result_of.get(rule_id)
        if rule is None or result is None:
            continue
        base = {
            "rule_id": rule_id,
            "rule_title": rule.title,
            "group": rule.group,
            "severity": result.severity,
        }
        pages = {(f.crawl_url_id, f.url) for f in findings}
        judged = result.passed + result.errors + result.warnings
        site_wide = judged >= MIN_PAGES and len(pages) >= MIN_PAGES and len(pages) / judged >= SITE_WIDE_SHARE
        if site_wide:
            found.append(
                {
                    **base,
                    "id": _pattern_id("site_wide", rule_id),
                    "kind": "site_wide",
                    "value": None,
                    "pages": len(pages),
                    "out_of": judged,
                    "share": round(len(pages) / judged, 4),
                    "explanation": f"{len(pages)} of the {judged} pages checked have this issue. "
                    + SITE_WIDE_CAUSE.get(rule.group, TEMPLATE_CAUSE),
                    "examples": _examples(list(pages)),
                }
            )
        else:
            in_section: dict[str, list[tuple[int, str]]] = defaultdict(list)
            for page in pages:
                section = section_of(page[1])
                if section is not None:
                    in_section[section].append(page)
            for section, affected in in_section.items():
                read = read_by_section.get(section, 0)
                elsewhere_read = read_total - read
                elsewhere = len(pages) - len(affected)
                share = len(affected) / read if read else 0.0
                rest = elsewhere / elsewhere_read if elsewhere_read else 0.0
                if len(affected) < MIN_PAGES or share < 0.5 or share < SECTION_RATIO * rest:
                    continue
                found.append(
                    {
                        **base,
                        "id": _pattern_id("section", rule_id, section),
                        "kind": "section",
                        "value": section,
                        "pages": len(affected),
                        "out_of": read,
                        "share": round(share, 4),
                        "explanation": (
                            f"{len(affected)} of the {read} pages read under {section} have this issue, "
                            f"against {round(rest * 100)}% of the pages read elsewhere. It probably comes "
                            "from the template or settings of that section."
                        ),
                        "examples": _examples(affected),
                    }
                )
        sharing: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
        for f in findings:
            for fact in shared_facts(f.evidence):
                sharing[fact].append((f.crawl_url_id, f.url))
        common = sorted(
            ((fact, shared) for fact, shared in sharing.items() if len(shared) >= SHARED_MIN_PAGES),
            key=lambda item: (-len(item[1]), item[0]),
        )[:PER_RULE_VALUES]
        for (kind, value), shared in common:
            thing = "robots.txt rule" if kind == "robots_rule" else THING.get(rule.group, "address")
            found.append(
                {
                    **base,
                    "id": _pattern_id("shared_value", rule_id, kind, value),
                    "kind": "shared_value",
                    "value": value,
                    "pages": len(shared),
                    "out_of": len(pages),
                    "share": round(len(shared) / len(pages), 4),
                    "explanation": (
                        f"The same {thing} is part of this issue on {len(shared)} pages. Fixing it where "
                        "it comes from, often a shared header, footer or template, fixes it on every "
                        "one of them."
                    ),
                    "examples": _examples(shared),
                }
            )
    found.sort(key=lambda p: (SEVERITY_ORDER.index(p["severity"]), -p["pages"], p["rule_id"], p["id"]))
    for item in found:
        item["basis"] = "inferred"
    return found[:MAX_PATTERNS]
