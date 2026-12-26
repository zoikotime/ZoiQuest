"""Health score and recommendations, worked out from a completed check run's stored rule results and
findings. Nothing here invents data: every figure comes from counts the rules stored.

Score (method "rule-pass-share-1", provisional until the index weights and thresholds are approved):

- Each rule that judged at least one subject counts once, whatever the number of pages, so a problem
  on many pages is not counted many times and related rules (which exclude each other's subjects) are
  not double counted.
- A rule's pass share is (passed + half of warnings) / (passed + errors + warnings): an error is a
  confirmed problem, a warning a likely one or one that depends on intent.
- Rules are weighted by severity: critical 10, high 5, medium 3, low 1. The score is 100 times the
  weighted average pass share, rounded down.
- Subjects that were not checked are left out, so a site is never penalized, nor rewarded, for what the
  crawl could not see. Rules that compare the whole site are left out unless coverage is complete.
- The score is withheld when the crawl has no coverage, when fewer than half of the applicable rule
  subjects were judged, or when no rule could be counted.
"""

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.checks.engine import RULES, SEVERITY_ORDER
from app.models import TechnicalCheckRun, TechnicalFinding, TechnicalRuleResult

PRELIMINARY = "preliminary"  # app.checks.runs.PRELIMINARY: a running crawl's results so far

METHOD = "rule-pass-share-1"
WEIGHTS = {"critical": 10, "high": 5, "medium": 3, "low": 1}
MIN_JUDGED_SHARE = 0.5
EXAMPLES = 5  # findings named for each recommendation
GROUP_PAGES = 10  # pages named for a finding about a group of pages
# The text a group of duplicate pages shares, by the name its stored evidence gives it.
SHARED_TEXT = ("title", "description")
# What these checks cannot see, and what each needs. Shown so a missing analysis is never read as fine.
UNAVAILABLE = [
    {"area": "core_web_vitals", "needs": "field or lab measurements in a real browser"},
    {"area": "rankings_and_traffic", "needs": "a Search Console connection"},
    # Topics come from each page's own text (app.analysis); how often people search for them does not.
    {"area": "keyword_demand", "needs": "search volume from a keyword data source"},
    {"area": "backlinks", "needs": "a licensed backlink source"},
]


@dataclass(frozen=True)
class Counted:
    rule_id: str
    group: str
    severity: str
    weight: int
    share: float
    judged: int
    errors: int
    warnings: int


def _counted(result: TechnicalRuleResult, coverage_complete: bool) -> Counted | None | str:
    """The rule's share, or why it is left out."""
    rule = RULES.get(result.rule_id)
    judged = result.passed + result.errors + result.warnings
    if rule is None:
        return "retired_rule"
    if judged == 0:
        # From the counts, not the state: a rule that found nothing to judge on the pages it read
        # while others were not read is incomplete, and still left out as not checked.
        return "not_checked" if result.not_checked else "not_applicable"
    if rule.site_wide and not coverage_complete:
        return "coverage_incomplete"
    share = (result.passed + 0.5 * result.warnings) / judged
    return Counted(
        result.rule_id, rule.group, result.severity, WEIGHTS[result.severity], share, judged, result.errors,
        result.warnings,
    )  # fmt: skip


def _weighted(items: list[Counted]) -> int | None:
    total = sum(c.weight for c in items)
    if not total:
        return None
    return int(100 * sum(c.weight * c.share for c in items) / total)


def score(run: TechnicalCheckRun, results: list[TechnicalRuleResult]) -> dict:
    coverage = run.crawl_coverage
    complete = coverage == "complete"
    counted: list[Counted] = []
    left_out: dict[str, int] = defaultdict(int)
    applicable = judged = 0
    for result in results:
        applicable += result.subjects  # subjects the rule applies to: judged or not checked
        judged += result.passed + result.errors + result.warnings
        item = _counted(result, complete)
        if isinstance(item, Counted):
            counted.append(item)
        else:
            left_out[item] += 1
    share = judged / applicable if applicable else None
    reason = None
    if run.status == PRELIMINARY:
        reason = "preliminary"  # the crawl is still running: its pages so far are not the site
    elif coverage in (None, "none"):
        reason = "no_coverage"
    elif share is None or share < MIN_JUDGED_SHARE:
        reason = "too_little_judged"
    elif not counted:
        reason = "no_rules_counted"
    groups: dict[str, list[Counted]] = defaultdict(list)
    for item in counted:
        groups[item.group].append(item)
    deductions = sorted(counted, key=lambda c: (-c.weight * (1 - c.share), c.rule_id))
    return {
        "state": "withheld" if reason else "provisional",
        "value": None if reason else _weighted(counted),
        "withheld_reason": reason,
        "method": METHOD,
        "coverage": coverage,
        "judged_share": round(share, 4) if share is not None else None,
        "rules_counted": len(counted),
        # Of the checks counted, those that found issues: the score counts checks, not issues.
        "rules_with_issues": sum(1 for c in counted if c.errors or c.warnings),
        "rules_left_out": dict(sorted(left_out.items())),
        "groups": [
            {"group": name, "value": None if reason else _weighted(items), "rules": len(items)}
            for name, items in sorted(groups.items())
        ],
        "top_deductions": [
            {
                "rule_id": c.rule_id,
                "severity": c.severity,
                "pass_share": round(c.share, 4),
                "points": round(100 * c.weight * (1 - c.share) / sum(i.weight for i in counted), 2),
            }
            for c in deductions[:5]
            if c.share < 1
        ],
        "unavailable": UNAVAILABLE,
    }


def recommendations(
    session: Session, run: TechnicalCheckRun, results: list[TechnicalRuleResult]
) -> list[dict]:
    """One recommendation per rule with issues: what, why, how, how many subjects, and the evidence
    behind it (the rule's findings, of which the first few are named). Ordered by priority: severity,
    then confirmed (errors) before likely (warnings), then the share of judged subjects affected."""
    findings = defaultdict(list)
    new = defaultdict(int)
    rows = session.execute(
        select(
            TechnicalFinding.rule_id,
            TechnicalFinding.id,
            TechnicalFinding.url,
            TechnicalFinding.subject,
            TechnicalFinding.change,
            func.row_number()
            .over(partition_by=TechnicalFinding.rule_id, order_by=TechnicalFinding.id)
            .label("n"),
        ).where(
            TechnicalFinding.run_id == run.id,
            TechnicalFinding.organization_id == run.organization_id,
        )
    ).all()
    for rule_id, finding_id, url, subject, change, n in rows:
        if change == "new":
            new[rule_id] += 1
        if n <= EXAMPLES:
            findings[rule_id].append({"finding_id": finding_id, "url": url, "subject": subject})
    _name_group_pages(session, run, findings)
    out = []
    for result in results:
        affected = result.errors + result.warnings
        rule = RULES.get(result.rule_id)
        if not affected or rule is None:
            continue
        judged = result.passed + affected
        out.append(
            {
                "rule_id": rule.id,
                "group": rule.group,
                "title": rule.title,
                "severity": result.severity,
                "confidence": "confirmed" if result.errors else "likely",
                "affected": affected,
                "findings": result.findings,
                "new_findings": new[rule.id],
                "judged": judged,
                "affected_share": round(affected / judged, 4),
                "not_checked": result.not_checked,
                "why": rule.why,
                "how": rule.fix,
                "detection": rule.detection,
                "limits": rule.limits,
                "examples": findings[rule.id],
            }
        )
    out.sort(
        key=lambda r: (
            SEVERITY_ORDER.index(r["severity"]),
            0 if r["confidence"] == "confirmed" else 1,
            -r["affected_share"],
            r["rule_id"],
        )
    )
    for rank, item in enumerate(out, start=1):
        item["priority"] = rank
    return out


def _name_group_pages(session: Session, run: TechnicalCheckRun, findings: dict[str, list[dict]]) -> None:
    """Names the pages of each group finding among the examples, from its stored evidence."""
    groups = [e["finding_id"] for examples in findings.values() for e in examples if e["subject"] == "group"]
    if not groups:
        return
    stored = dict(
        session.execute(
            select(TechnicalFinding.id, TechnicalFinding.evidence).where(
                TechnicalFinding.organization_id == run.organization_id,
                TechnicalFinding.id.in_(groups),
            )
        ).all()
    )
    for rule_id, examples in findings.items():
        findings[rule_id] = [
            group_pages(e, stored.get(e["finding_id"]) or {}) if e["subject"] == "group" else e
            for e in examples
        ]


def group_pages(example: dict, evidence: dict) -> dict:
    """A group finding with its pages (the first GROUP_PAGES of them, and how many there are) and the
    text they share, as its stored evidence names them. Without stored pages it stays as it is, shown
    by its first page."""
    pages = evidence.get("pages") if isinstance(evidence.get("pages"), dict) else {}
    items = pages.get("items") or []
    urls = [p["url"] for p in items if isinstance(p, dict) and isinstance(p.get("url"), str)]
    if not urls:
        return example
    total = pages.get("total")
    shared = next(
        (
            {"field": name, "value": evidence[name]}
            for name in SHARED_TEXT
            if isinstance(evidence.get(name), str)
        ),
        None,
    )
    return {
        **example,
        "pages": urls[:GROUP_PAGES],
        "pages_total": max(total, len(urls)) if isinstance(total, int) else len(urls),
        "shared": shared,
    }
