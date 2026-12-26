"""A crawl's analysis as a PDF report, from the same stored results as the console's report.

collect() reads the crawl's final check run, its analysis and its coverage; it estimates nothing,
and a figure that is not known is left out. page_html() lays them out for A4 from escaped text, with
the charts drawn as inline SVG. print_pdf() prints that page with the installed browser the renderer
uses (by its channel), with JavaScript off, the browser offline and every request refused, so nothing
in the report can reach the network. One report is printed at a time.
"""

from __future__ import annotations

import asyncio
import html
import logging
import sys
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.analysis import service as analyses
from app.auth.identity import OrgAccess
from app.checks import insights, patterns, reading
from app.checks.engine import RULES
from app.collection import summary
from app.core.config import Settings
from app.core.errors import ApiError
from app.crawling.service import PUBLIC
from app.models.crawl import Crawl
from app.models.site import Site

log = logging.getLogger(__name__)

PRINT_TIMEOUT_SECONDS = 60
WAIT_FOR_PRINTER_SECONDS = 30
_printer = threading.Lock()

SEVERITIES = ("critical", "high", "medium", "low")
SEVERITY_LABEL = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
# The console's colours (components/charts/segmented-bar.tsx): status colours always come with a label.
GOOD, WARNING, SERIOUS, CRITICAL, NEUTRAL, SERIES = (
    "#0aac23",
    "#fbb315",
    "#f18a59",
    "#dc3c3d",
    "#9aa6b6",
    "#257de0",
)
SEVERITY_COLOR = {"critical": CRITICAL, "high": SERIOUS, "medium": WARNING, "low": NEUTRAL}
STATUS_CLASS = {
    "2xx": ("OK (2xx)", GOOD),
    "3xx": ("Redirect (3xx)", NEUTRAL),
    "4xx": ("Client error (4xx)", SERIOUS),
    "5xx": ("Server error (5xx)", CRITICAL),
}
GROUP_LABEL = {
    "http": "HTTP status",
    "redirects": "Redirects",
    "indexing": "Indexing",
    "meta": "Metadata",
    "headings": "Headings",
    "images": "Images",
    "links": "Links and structure",
    "page": "Pages",
    "structured_data": "Structured data",
    "sitemaps": "Sitemaps",
    "sitemap_entries": "Sitemap entries",
    "canonical": "Canonicals",
    "international": "Language and hreflang",
    "resources": "Page resources",
    "content": "Content",
    "javascript": "JavaScript rendering",
    "other": "Other checks",
}
INDEXABILITY = {
    "indexable": "Indexable",
    "noindex": "Noindex",
    "canonicalised": "Canonical points elsewhere",
    "redirect": "Redirect",
    "client_error": "Client error (4xx)",
    "server_error": "Server error (5xx)",
    "blocked_by_robots": "Blocked by robots.txt",
    "not_html": "Not an HTML page",
    "unreachable": "Could not be read",
}
COVERAGE_REASON = {
    "depth_limit": "the depth limit was reached",
    "time_limit": "the time limit was reached",
    "discovery_limit": "the limit on addresses found was reached",
    "not_reached": "some addresses were not reached",
    "cancelled": "the crawl was cancelled",
    "unread_pages": "some pages could not be read",
    "no_pages_analysed": "no page could be analysed",
    "robots_unreachable": "robots.txt could not be read",
    "site_unreachable": "the site could not be reached",
    "site_refused": "the site refused the crawler",
    "error": "an unexpected error stopped the crawl",
}
WITHHELD = {
    "preliminary": "Given when the crawl ends.",
    "too_little_judged": "Too little of the site could be checked for a fair score. Analyse more pages.",
    "no_coverage": "No page could be read.",
    "no_rules_counted": "No check could be judged on these pages.",
}
UNAVAILABLE_AREA = {
    "core_web_vitals": "Core Web Vitals",
    "rankings_and_traffic": "Rankings and traffic",
    "keyword_demand": "Search demand for keywords",
    "backlinks": "Backlinks",
}
LINK_KIND = {"external_link": "Links to other sites", "image": "Images"}
# Why an address was not requested (app.collection.summary).
NOT_REQUESTED = {
    "robots": "disallowed by robots.txt",
    "robots_unreachable": "robots.txt could not be read",
    "host_limit": "over the limit of 25 per site",
    "crawl_delay": "the site asks for a longer delay than the checks allow",
    "refused_by_policy": "refused by the address safety rules",
    "host_refused": "the site kept refusing requests",
    "time_limit": "the checks reached their time limit",
    "not_reached": "the checks stopped before them",
    "over_limit": "over the crawl's limit of checks",
}
UNVERIFIED = {"timeout": "timed out", "network_error": "network error", "check_failed": "check failed"}
TOP_FIXES = 5
EXAMPLES = insights.EXAMPLES
TOPICS = 10  # as on the console's overview
CONFIDENCE = {"confirmed": "Confirmed issue", "likely": "Likely issue: check before changing"}
# What each state of a check means, as the console's All checks tab says it.
CHECK_STATES = (
    ("Passed", "everything the check applies to was checked, and nothing was found."),
    ("Issues found", "the check found at least one issue."),
    (
        "Incomplete",
        "nothing was found where the check could look, but some addresses could not be checked and may "
        "have issues.",
    ),
    (
        "Not checked",
        "nothing could be judged, for example because the pages it needs were not read, or it needs "
        "every page of the site.",
    ),
    ("Not applicable", "the pages read had nothing for the check to judge, for example no redirects."),
)


# What the report holds


def collect(session: Session, access: OrgAccess, crawl: Crawl) -> dict:
    """The crawl's final results for the report. 409 while they are not final: a report is only
    printed from a finished crawl's final checks and analysis."""
    run = reading.completed_run(session, access, crawl, final_only=True)
    row = analyses.analysis_of(session, access, crawl)
    if analyses.state(crawl, row) not in ("completed", "outdated") or row is None or not row.data:
        raise ApiError(409, "analysis_not_available", "The report is ready once the analysis has finished.")
    site = session.get(Site, crawl.site_id)
    results = reading.rule_results(session, run, access)
    causes: dict[str, list[dict]] = defaultdict(list)
    for cause in patterns.patterns(session, run, results):
        causes[cause["rule_id"]].append(cause)
    # Group findings among the examples name their pages (insights.group_pages).
    recommendations = [
        {**item, "causes": causes.get(item["rule_id"], [])}
        for item in insights.recommendations(session, run, results)
    ]
    totals = run.summary or {}
    data = row.data
    return {
        "host": crawl.host,
        "origin": site.origin if site else f"https://{crawl.host}",
        "public": crawl.mode == PUBLIC,
        "analysed_at": crawl.finished_at or run.created_at,
        "max_pages": crawl.max_pages,
        "coverage": (crawl.effective_coverage, crawl.effective_coverage_reason),
        "ruleset_version": run.ruleset_version,
        "score": insights.score(run, results),
        "findings": totals.get("findings") or {},
        "rules": totals.get("rules") or {},
        "rules_total": totals.get("rulesTotal"),
        "by_group": issues_by_group(results),
        "recommendations": recommendations,
        "overview": data.get("overview") or {},
        "links": data.get("links") or {},
        "content": data.get("content") or {},
        "certain": bool(data.get("certain")),
        "link_checks": summary.link_checks(session, crawl),
    }


def issues_by_group(results) -> dict[str, int]:
    """Issues found by each category: findings, as in the total of issues found, so a group of pages
    sharing one title is one issue, not one per page. A rule no longer defined counts under other
    checks, so the categories add up to that total."""
    by_group: dict[str, int] = defaultdict(int)
    for result in results:
        rule = RULES.get(result.rule_id)
        if result.findings:
            by_group[rule.group if rule else "other"] += result.findings
    return dict(by_group)


# The page


def _e(value) -> str:
    return html.escape(str(value), quote=True)


def _n(value) -> str:
    return f"{value:,}" if isinstance(value, int) else _e(value)


def _pct(part: int, whole: int) -> str:
    if not whole:
        return ""
    share = part / whole * 100
    return f"{share:.0f}%" if share >= 1 or share == 0 else "<1%"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _path(url: str, origin: str) -> str:
    """An address on the site as its path, so long addresses stay readable; others in full."""
    parts = urlsplit(url)
    if f"{parts.scheme}://{parts.netloc}".lower() == origin.lower().rstrip("/"):
        return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return url


def _date(value: datetime | None) -> str:
    return f"{value.day} {value:%b %Y}" if value else ""


def _coverage_note(report: dict) -> str | None:
    state, reason = report["coverage"]
    if not state or state == "complete" or reason == "in_progress":
        return None
    if reason == "page_limit":
        return f"Stopped at the {report['max_pages']:,}-page limit"
    return f"Partial: {COVERAGE_REASON.get(reason, (reason or 'partial crawl').replace('_', ' '))}"


def _bars(rows: list[tuple[str, int]], unit: str, color: str = SERIES) -> str:
    """Ranked horizontal bars, one hue, with the figure beside each bar."""
    rows = [(label, value) for label, value in rows if value]
    if not rows:
        return '<p class="muted">Nothing to show.</p>'
    top = max(value for _, value in rows)
    out = []
    for label, value in rows:
        width = max(value / top * 100, 1.5)
        out.append(
            f'<div class="bar"><span class="bar-label">{_e(label)}</span>'
            f'<span class="bar-track"><span class="bar-fill" '
            f'style="width:{width:.1f}%;background:{color}"></span></span>'
            f'<span class="bar-value">{_n(value)}</span></div>'
        )
    return f'<div class="bars" aria-label="{_e(unit)}">{"".join(out)}</div>'


def _segments(parts: list[tuple[str, int, str]]) -> str:
    """A part-to-whole bar with a 2 px gap between parts, and a legend with the figures."""
    parts = [p for p in parts if p[1]]
    total = sum(p[1] for p in parts)
    if not total:
        return '<p class="muted">Nothing to show.</p>'
    blocks = "".join(
        f'<span style="flex-grow:{value};background:{color}" title="{_e(label)}: {value:,}"></span>'
        for label, value, color in parts
    )
    legend = "".join(
        f'<li><span class="swatch" style="background:{color}"></span>{_e(label)}'
        f'<span class="legend-value">{_n(value)} · {_pct(value, total)}</span></li>'
        for label, value, color in parts
    )
    return (
        f'<div class="segments" role="img" aria-label="Share of {total:,}">{blocks}</div>'
        f'<ul class="legend">{legend}</ul>'
    )


def _score_tile(score: dict) -> str:
    if score.get("state") == "withheld" or score.get("value") is None:
        reason = WITHHELD.get(score.get("withheld_reason") or "", "Not enough evidence for a score.")
        return (
            '<div class="tile"><div class="tile-label">Health score</div>'
            '<div class="tile-value muted-value">Not scored</div>'
            f'<div class="tile-note">{_e(reason)}</div></div>'
        )
    value = int(score["value"])
    band, color = (
        ("Good", GOOD) if value >= 80 else ("Needs work", WARNING) if value >= 50 else ("Poor", CRITICAL)
    )
    counted, with_issues = score.get("rules_counted"), score.get("rules_with_issues")
    detail = (
        f'<div class="tile-note">{with_issues:,} of {counted:,} scored checks found issues</div>'
        if isinstance(counted, int) and isinstance(with_issues, int)
        else ""
    )
    # Provisional until its weights are approved; the report says so wherever it shows the score.
    if score.get("state") == "provisional":
        band = f"{band} (provisional)"
    return (
        '<div class="tile"><div class="tile-label">Health score</div>'
        f'<div class="tile-value">{value}<span class="of"> / 100</span></div>'
        f'<div class="tile-note"><span class="dot" style="background:{color}"></span>{band}</div>'
        f"{detail}"
        f'<div class="meter"><span style="width:{value}%;background:{color}"></span></div></div>'
    )


def _unverified(reason: str, n: int) -> str:
    if reason.startswith("http_") and reason[5:].isdigit():
        return f"{n:,} answered {reason[5:]}"
    return f"{n:,} {UNVERIFIED.get(reason, reason.replace('_', ' '))}"


def link_check_lines(checks: dict) -> list[str]:
    """How the links to other sites and the images were checked, one line each, counted per address."""
    if checks.get("status") != "completed":
        return [
            {
                "failed": "The link and image checks failed, so no link or image was judged.",
                "running": "The link and image checks had not finished.",
            }.get(checks.get("status") or "", "Links and images were not checked.")
        ]
    lines = []
    for kind in checks.get("kinds") or []:
        label = LINK_KIND.get(kind["kind"], kind["kind"])
        if not kind["found"]:
            lines.append(f"{label}: none on the pages read.")
            continue
        answers = [
            f"{kind['ok']:,} OK" if kind["ok"] else "",
            f"{kind['redirected']:,} {'works' if kind['redirected'] == 1 else 'work'} after a redirect"
            if kind["redirected"]
            else "",
            f"{kind['broken']:,} broken" if kind["broken"] else "",
            (
                f"{kind['not_verifiable']:,} could not be verified ("
                + ", ".join(_unverified(r, n) for r, n in kind["not_verifiable_reasons"].items())
                + ")"
            )
            if kind["not_verifiable"]
            else "",
        ]
        line = f"{label}: {kind['found']:,} found, {kind['requested']:,} checked"
        answered = ", ".join(a for a in answers if a)
        line += f": {answered}." if answered else "."
        if kind["not_requested"]:
            reasons = ", ".join(
                f"{n:,} {NOT_REQUESTED.get(r, r.replace('_', ' '))}"
                for r, n in kind["not_requested_reasons"].items()
            )
            line += f" {kind['not_requested']:,} not requested: {reasons}."
        lines.append(line)
    return lines


def _structured_data_line(structured: dict) -> list[str]:
    """How many pages read have structured data in the HTML as sent, in the formats that were recorded
    for them all."""
    types = ", ".join(t.get("type", "") for t in structured.get("types", [])[:6] if isinstance(t, dict))
    named = f": {types}" if types else ""
    pages = structured.get("pages_with_structured_data")
    if isinstance(pages, int):
        if pages == 0:
            return ["No page read has structured data in its HTML (JSON-LD, microdata or RDFa)"]
        return [
            f"{_plural(pages, 'page')} with structured data in the HTML (JSON-LD, microdata or RDFa){named}"
        ]
    json_ld = structured.get("pages_with_json_ld")
    if isinstance(json_ld, int):
        unknown = " (microdata and RDFa not recorded)"
        return [f"{_plural(json_ld, 'page')} with JSON-LD structured data{named}{unknown}"]
    return []


def _depth_note(certain: bool, depth: dict) -> str:
    """Whether every depth shown is exact: up to depth.exact_up_to they are (all when it is null)."""
    if certain:
        return ""
    if "exact_up_to" not in depth:  # an analysis from before this was recorded
        return "On a partial crawl, a page may be closer than shown."
    up_to = depth["exact_up_to"]
    deepest = max((b["depth"] for b in depth.get("buckets") or []), default=0)
    if up_to is None or deepest <= up_to:
        return ""
    return (
        f"Depths up to {_plural(up_to, 'click')} are exact; a page shown deeper may be closer, "
        "because some pages were not read."
    )


def _score_about(score: dict) -> str:
    """How the score is worked out, and the checks that lowered it most, by their titles."""
    text = (
        "The health score is the share of checks passed, weighted by severity (critical 10, high 5, "
        "medium 3, low 1). Each check counts once, however many pages it affects: it counts checks, not "
        "issues. It is not given when too little of the site could be checked."
    )
    lowered = [
        f"{_e(RULES[d['rule_id']].title)} ({_e(d['severity'])})"
        for d in score.get("top_deductions") or []
        if d.get("rule_id") in RULES
    ][:3]
    if score.get("state") == "provisional":
        text += " It is provisional: how much each check counts may still change."
    if score.get("value") is not None and lowered:
        text += f" Lowered most by: {', '.join(lowered)}."
    return text


def _tile(label: str, value: str, note: str = "") -> str:
    note_html = f'<div class="tile-note">{note}</div>' if note else ""
    return (
        f'<div class="tile"><div class="tile-label">{_e(label)}</div>'
        f'<div class="tile-value">{value}</div>{note_html}</div>'
    )


def _affected(item: dict) -> str:
    if item["judged"] == 1 and item["affected"] == 1:
        return "Whole site"
    return f"{_plural(item['affected'], 'page')} of {item['judged']:,}"


def _cause(cause: dict) -> str:
    share = f"{cause['pages']:,} of {cause['out_of']:,} pages"
    if cause.get("kind") == "site_wide":
        return f"This appears on {share}, so it most likely comes from a shared template or setting."
    if cause.get("kind") == "section" and cause.get("value"):
        return f"{share} with this issue are under {cause['value']}, so start with that section's template."
    if cause.get("kind") == "shared_value" and cause.get("value"):
        return f"The same item ({cause['value']}) causes it on {share}."
    return str(cause.get("explanation") or "")


def _severity(severity: str) -> str:
    return (
        '<span class="pill">'
        f'<span class="dot" style="background:{SEVERITY_COLOR.get(severity, NEUTRAL)}"></span>'
        f"{_e(SEVERITY_LABEL.get(severity, severity))}</span>"
    )


def _group(group: str) -> str:
    return GROUP_LABEL.get(group) or group.replace("_", " ").capitalize()


def _where(example: dict, origin: str) -> str:
    """Where one finding is: its address as a path, or the whole site, as the console shows it."""
    if not example.get("url"):
        return "The whole site"
    if example.get("pages"):
        return _group_where(example, origin)
    where = _e(_path(example["url"], origin))
    if example.get("subject") == "group":
        where += ' <span class="muted">and the pages that share it</span>'
    return where


def _group_where(example: dict, origin: str) -> str:
    """A group of pages: what they share, then the pages themselves, the first GROUP_PAGES of them."""
    total, shared = example["pages_total"], example.get("shared")
    if shared:
        lead = f"These {total:,} pages share the {_e(shared['field'])} “{_e(shared['value'])}”:"
    else:
        lead = f"A group of {total:,} pages:"
    shown = example["pages"][: insights.GROUP_PAGES]
    items = "".join(f"<li>{_e(_path(url, origin))}</li>" for url in shown)
    if total > len(shown):
        items += f'<li class="muted">and {total - len(shown):,} more</li>'
    return f'{lead}<ul class="group">{items}</ul>'


def _recommendation(item: dict, origin: str, number: int) -> str:
    confidence = CONFIDENCE.get(item.get("confidence") or "", CONFIDENCE["likely"])
    shown = item.get("examples", [])[:EXAMPLES]
    examples = "".join(f"<li>{_where(example, origin)}</li>" for example in shown)
    more = item["findings"] - len(shown)
    if examples and more > 0:
        examples += f'<li class="muted">and {more:,} more, listed in ZoiQuest</li>'
    cause = next((_cause(c) for c in item.get("causes", []) if _cause(c)), "")
    return (
        '<section class="rec">'
        f'<div class="rec-head"><span class="rec-number">{number}</span><h3>{_e(item["title"])}</h3></div>'
        f'<div class="rec-meta">{_severity(item["severity"])}<span>{_e(confidence)}</span>'
        f"<span>{_e(_affected(item))}</span><span>{_e(_group(item['group']))}</span></div>"
        f'<div class="rec-body"><div><h4>What to do</h4><p>{_e(item.get("how") or "")}</p></div>'
        f"<div><h4>Why it matters</h4><p>{_e(item.get('why') or '')}</p></div></div>"
        + (
            f'<p class="cause"><strong>One fix may cover many pages.</strong> {_e(cause)}</p>'
            if cause
            else ""
        )
        + (f'<h4>Where</h4><ul class="where">{examples}</ul>' if examples else "")
        + "</section>"
    )


def _figure(title: str, body: str, note: str = "") -> str:
    note_html = f'<p class="figure-note">{_e(note)}</p>' if note else ""
    return f'<section class="figure"><h3>{_e(title)}</h3>{body}{note_html}</section>'


def page_html(report: dict) -> str:  # noqa: C901 - one block per part of the report
    origin = report["origin"]
    overview = report["overview"]
    fetched = overview.get("fetched") or {}
    pages_read = fetched.get("pages_read")
    addresses = overview.get("addresses")
    findings = report["findings"]
    severity_totals = {s: sum((findings.get(s) or {}).values()) for s in SEVERITIES}
    issues = sum(severity_totals.values())
    indexability = overview.get("indexability") or {}
    known = indexability.get("known") or 0
    indexable = next(
        (s["addresses"] for s in indexability.get("states", []) if s.get("state") == "indexable"), None
    )
    recommendations = report["recommendations"]
    note = _coverage_note(report)

    facts = [f"Analysed {_e(_date(report['analysed_at']))}"]
    if isinstance(pages_read, int):
        facts.append(_plural(pages_read, "page") + " read")
    if isinstance(addresses, int):
        facts.append(_plural(addresses, "address", "addresses") + " found")
    facts.append("Public website" if report["public"] else "Your website")
    if note:
        facts.append(_e(note))

    tiles = [
        _score_tile(report["score"]),
        _tile(
            "Pages read",
            _n(pages_read) if isinstance(pages_read, int) else "—",
            f"of {addresses:,} addresses found" if isinstance(addresses, int) else "",
        ),
        _tile(
            "Issues found",
            _n(issues),
            " ".join(
                f'<span class="pill"><span class="dot" style="background:{SEVERITY_COLOR[s]}"></span>'
                f"{SEVERITY_LABEL[s]} {severity_totals[s]:,}</span>"
                for s in SEVERITIES
                if severity_totals[s]
            )
            or "None of the checks found an issue",
        ),
        _tile(
            "Indexable pages",
            _n(indexable) if isinstance(indexable, int) else "—",
            f"{_pct(indexable, known)} of {known:,} pages" if isinstance(indexable, int) and known else "",
        ),
    ]

    fix_first = "".join(
        f'<li><span class="rank">{i}</span><div><div class="fix-title">{_e(item["title"])}</div>'
        f'<div class="fix-meta">{_severity(item["severity"])}<span>{_e(_affected(item))}</span></div>'
        f"<p>{_e(item.get('how') or '')}</p></div></li>"
        for i, item in enumerate(recommendations[:TOP_FIXES], start=1)
    )

    figures = []
    if issues:
        figures.append(
            _figure(
                "Issues by severity",
                _segments([(SEVERITY_LABEL[s], severity_totals[s], SEVERITY_COLOR[s]) for s in SEVERITIES]),
            )
        )
    if report["by_group"]:
        rows = sorted(
            ((_group(g), n) for g, n in report["by_group"].items()),
            key=lambda r: -r[1],
        )
        figures.append(_figure("Issues by category", _bars(rows, "issues")))
    status = overview.get("status") or {}
    if status.get("classes"):
        codes = ", ".join(
            f"{c['status']}: {c['addresses']:,}" for c in status.get("codes", []) if c.get("status")
        )
        parts = []
        for c in status["classes"]:
            label, color = STATUS_CLASS.get(c["class"], (c["class"], NEUTRAL))
            parts.append((label, c["addresses"], color))
        figures.append(_figure("Page status", _segments(parts), f"Status codes: {codes}" if codes else ""))
    if indexability.get("states"):
        figures.append(
            _figure(
                "Indexability",
                _bars(
                    [
                        (INDEXABILITY.get(s["state"], s["state"]), s["addresses"])
                        for s in indexability["states"]
                    ],
                    "pages",
                ),
            )
        )
    depth = overview.get("depth") or {}
    if depth.get("buckets"):
        rows = [
            ("Home page" if b["depth"] == 0 else _plural(b["depth"], "click"), b["pages"])
            for b in depth["buckets"]
        ]
        if depth.get("not_linked"):
            rows.append(("Not linked from other pages", depth["not_linked"]))
        figures.append(_figure("Click depth", _bars(rows, "pages"), _depth_note(report["certain"], depth)))
    timing = overview.get("response_time") or {}
    if timing.get("buckets") and timing.get("count"):
        figures.append(
            _figure(
                "Response time",
                _bars([(b["label"], b["pages"]) for b in timing["buckets"]], "pages"),
                f"Median {timing['median']:,} ms. Time to download each page's HTML; "
                "not a Core Web Vitals measurement.",
            )
        )
    words = overview.get("main_text_words") or {}
    if words.get("buckets") and words.get("count"):
        figures.append(
            _figure(
                "Words of main text",
                _bars([(b["label"], b["pages"]) for b in words["buckets"]], "pages"),
                f"Median {words['median']:,} words, without navigation and footer text.",
            )
        )

    facts_list = []
    https = overview.get("https") or {}
    if isinstance(https.get("pages_https"), int):
        total = (https.get("pages_https") or 0) + (https.get("pages_http") or 0)
        line = f"{https['pages_https']:,} of {total:,} pages served over HTTPS"
        if https.get("pages_with_insecure_resources"):
            line += f"; {_plural(https['pages_with_insecure_resources'], 'page')} load insecure resources"
        facts_list.append(line)
    facts_list.extend(_structured_data_line(overview.get("structured_data") or {}))
    links = report["links"]
    totals = links.get("totals") or {}
    if isinstance(totals.get("internal_followed"), int):
        facts_list.append(
            f"{totals['internal_followed']:,} internal links and "
            f"{totals.get('external', 0):,} external links on the pages read, "
            "each address counted once per page"
        )
    weak = (links.get("weak") or {}).get("total")
    if isinstance(weak, int):
        facts_list.append(f"{_plural(weak, 'page')} with weak internal linking")
    readability = (report["content"].get("readability") or {}) if report["content"].get("evaluated") else {}
    if readability.get("count"):
        facts_list.append(f"Median reading ease {readability['median']} (Flesch, English pages)")

    important = [
        f"<li>{_e(item.get('title') or _path(item['url'], origin))}"
        f'<span class="muted"> · {_e(_path(item["url"], origin))} · '
        f"{_plural(item.get('inbound') or 0, 'link')} in</span></li>"
        for item in (links.get("important") or [])[:5]
        if item.get("url")
    ]
    topics = [
        t
        for t in (report["content"].get("topics") or [])[:TOPICS]
        if t.get("term") and isinstance(t.get("pages"), int)
    ]
    # Shown by the pages that use them; sorted() keeps the analysis's order for equal counts.
    topics = sorted(topics, key=lambda t: -t["pages"])

    rules = report["rules"]
    checks_line = (
        f"{report['rules_total']:,} checks: {rules.get('issues', 0):,} found issues, "
        f"{rules.get('passed', 0):,} passed, {rules.get('incomplete', 0):,} incomplete, "
        f"{rules.get('not_checked', 0):,} not checked and "
        f"{rules.get('not_applicable', 0):,} not applicable."
        if isinstance(report.get("rules_total"), int)
        else ""
    )
    found_rows = "".join(
        f"<tr><td>{_e(r['title'])}</td><td>{_e(_group(r['group']))}</td>"
        f"<td>{_severity(r['severity'])}</td><td class='num'>{_e(_affected(r))}</td></tr>"
        for r in recommendations
    )
    unavailable = ", ".join(
        UNAVAILABLE_AREA.get(u["area"], u["area"].replace("_", " "))
        for u in report["score"].get("unavailable", [])
    )

    body = [
        '<header class="cover">',
        '<div class="brand">ZoiQuest · Website analysis</div>',
        f"<h1>{_e(report['host'])}</h1>",
        f'<div class="origin">{_e(origin)}</div>',
        f'<div class="facts">{" · ".join(facts)}</div>',
        "</header>",
        f'<div class="tiles">{"".join(tiles)}</div>',
    ]
    if fix_first:
        body.append(
            f'<section class="card"><h2>Fix these first</h2><ol class="fix">{fix_first}</ol></section>'
        )
    else:
        body.append(
            '<section class="card"><h2>Fix these first</h2>'
            "<p>None of the checks found an issue on the pages read.</p></section>"
        )
    if figures:
        body.append('<h2 class="section-title break">Site health</h2>')
        body.append(f'<div class="grid">{"".join(figures)}</div>')
    if facts_list or important or topics:
        body.append('<section class="card keep"><h2>Content and links</h2>')
        if facts_list:
            body.append(f'<ul class="facts-list">{"".join(f"<li>{_e(f)}</li>" for f in facts_list)}</ul>')
        if important:
            body.append(f'<h4>Most linked pages</h4><ul class="plain">{"".join(important)}</ul>')
        if topics:
            body.append(
                "<h4>Main topics</h4>"
                '<p class="figure-note">The terms the site\'s text is most about, and how many pages use '
                "them.</p>"
                '<p class="topics">'
                + "".join(f"<span>{_e(t['term'])} · {_plural(t['pages'], 'page')}</span>" for t in topics)
                + "</p>"
            )
        body.append("</section>")
    if recommendations:
        body.append('<h2 class="section-title">Recommendations</h2>')
        fixes = _plural(len(recommendations), "fix", "fixes")
        covered = _plural(sum(item["findings"] for item in recommendations), "issue")
        order = ", the most important first" if len(recommendations) > 1 else ""
        body.append(f'<p class="lead">{fixes} for {covered}{order}.</p>')
        body.extend(_recommendation(item, origin, i) for i, item in enumerate(recommendations, start=1))
    body.append('<h2 class="section-title">All checks</h2>')
    if checks_line:
        body.append(f'<p class="lead">{_e(checks_line)}</p>')
        body.append(
            '<ul class="states">'
            + "".join(f"<li><strong>{_e(name)}:</strong> {_e(text)}</li>" for name, text in CHECK_STATES)
            + "</ul>"
        )
    if found_rows:
        body.append(
            '<table class="checks"><thead><tr><th>Check that found issues</th><th>Category</th>'
            "<th>Severity</th>"
            f'<th class="num">Affected</th></tr></thead><tbody>{found_rows}</tbody></table>'
        )
    checked = link_check_lines(report["link_checks"])
    body.append(
        '<section class="keep"><h4>Links and images checked</h4>'
        '<p class="figure-note">Each address counted once for the whole site.</p><ul class="states">'
        + "".join(f"<li>{_e(line)}</li>" for line in checked)
        + "</ul></section>"
    )
    about = [
        f"Figures come from the pages ZoiQuest read on {_e(_date(report['analysed_at']))}, with version "
        f"{_e(report['ruleset_version'])} of the checks.",
        "A check that could not be judged is never counted as passed.",
        _score_about(report["score"]),
    ]
    if unavailable:
        about.append(f"Not measured by crawling: {_e(unavailable)}.")
    body.append(
        '<section class="about"><h4>About this report</h4><ul>'
        + "".join(f"<li>{a}</li>" for a in about)
        + "</ul></section>"
    )

    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{_e(report['host'])} · Website analysis</title><style>{STYLE}</style></head>"
        f"<body>{''.join(body)}</body></html>"
    )


STYLE = (Path(__file__).parent / "report.css").read_text(encoding="utf-8")


# Printing


def _footer(host: str) -> str:
    return (
        '<div style="font-family: Segoe UI, Arial, sans-serif; font-size: 7.5px; color: #586880; '
        "width: 100%; "
        'padding: 0 15mm; display: flex; justify-content: space-between;">'
        f"<span>ZoiQuest · {_e(host)}</span>"
        '<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>'
    )


async def _print(page_source: str, host: str, settings: Settings) -> bytes:
    from playwright.async_api import async_playwright

    from app.collection.rendering import BROWSER_ARGS

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            channel=settings.render_browser_channel,
            headless=True,
            chromium_sandbox=True,
            args=list(BROWSER_ARGS),
        )
        try:
            context = await browser.new_context(
                java_script_enabled=False, offline=True, accept_downloads=False
            )
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            await page.set_content(page_source, wait_until="load")
            return await page.pdf(
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                display_header_footer=True,
                header_template="<div></div>",
                footer_template=_footer(host),
            )
        finally:
            await browser.close()


def print_pdf(page_source: str, host: str, settings: Settings) -> bytes:
    """Prints the report page to PDF bytes. 503 if the browser cannot be used or another report is
    being printed for too long."""
    if not _printer.acquire(timeout=WAIT_FOR_PRINTER_SECONDS):
        raise ApiError(503, "report_busy", "Another report is being prepared. Try again in a moment.")
    try:
        factory = asyncio.ProactorEventLoop if sys.platform == "win32" else None
        with asyncio.Runner(loop_factory=factory) as runner:
            return runner.run(asyncio.wait_for(_print(page_source, host, settings), PRINT_TIMEOUT_SECONDS))
    except ApiError:
        raise
    except Exception as exc:
        log.warning("The PDF report could not be printed: %s: %s", type(exc).__name__, str(exc)[:200])
        raise ApiError(
            503, "report_unavailable", "The PDF report could not be prepared. Try again later."
        ) from exc
    finally:
        _printer.release()
