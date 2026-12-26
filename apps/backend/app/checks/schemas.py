"""Response shapes for technical check results. JSON field names are camelCase, as in the console.

Missing values are null, never zero: a finding that was never compared has a null change, and a
rule's counts are what it saw (subjects = passed + errors + warnings + not checked)."""

import uuid
from datetime import datetime

from app.checks.engine import RULES, RULESET_VERSION, Rule
from app.checks.reading import ChangeItem
from app.crawling.schemas import CoverageOut as CrawlCoverageOut
from app.crawling.schemas import LiveOut
from app.models import TechnicalCheckRun, TechnicalFinding, TechnicalFindingResolution, TechnicalRuleResult
from app.sites.schemas import Schema


class CoverageOut(Schema):
    """The crawl's coverage the run used, and its basis (see the crawl's coverage); basis is null
    for runs made before coverage had a basis."""

    state: str | None
    reason: str | None
    basis: str | None = None


class FirstSeenOut(Schema):
    """The earliest crawl known to report the finding; crawlId is null when that crawl was deleted."""

    crawl_id: uuid.UUID | None
    at: datetime | None


class RuleOut(Schema):
    id: str
    group: str
    title: str
    severity: str
    home_severity: str | None
    site_wide: bool
    counts: str  # addresses, site or resources
    why: str
    detection: str
    fix: str
    limits: str

    @classmethod
    def of(cls, rule: Rule) -> "RuleOut":
        return cls(
            id=rule.id,
            group=rule.group,
            title=rule.title,
            severity=rule.severity,
            home_severity=rule.home_severity,
            site_wide=rule.site_wide,
            counts=rule.counts,
            why=rule.why,
            detection=rule.detection,
            fix=rule.fix,
            limits=rule.limits,
        )


class RuleCatalogueOut(Schema):
    ruleset_version: str
    total: int
    items: list[RuleOut]


class RuleResultOut(Schema):
    """passed: everything it applies to was checked and nothing was found; incomplete: something
    was not checked, or (for a rule across the site) the crawl did not reach every page;
    not_checked: nothing could be; not_applicable: it applied to nothing."""

    rule_id: str
    title: str | None  # null for a rule no longer in the rule set
    group: str | None
    severity: str
    site_wide: bool
    state: str
    subjects: int
    passed: int
    errors: int
    warnings: int
    not_checked: int
    not_applicable: int
    findings: int
    not_checked_reasons: dict[str, int]
    not_applicable_reasons: dict[str, int]
    note: str | None

    @classmethod
    def of(cls, r: TechnicalRuleResult) -> "RuleResultOut":
        rule = RULES.get(r.rule_id)
        return cls(
            rule_id=r.rule_id,
            title=rule.title if rule else None,
            group=rule.group if rule else None,
            severity=r.severity,
            site_wide=r.site_wide,
            state=r.state,
            subjects=r.subjects,
            passed=r.passed,
            errors=r.errors,
            warnings=r.warnings,
            not_checked=r.not_checked,
            not_applicable=r.not_applicable,
            findings=r.findings,
            not_checked_reasons=r.not_checked_reasons or {},
            not_applicable_reasons=r.not_applicable_reasons or {},
            note=r.note,
        )


class ComparedOut(Schema):
    """The crawl the run was compared with when it ran (crawlId null when that crawl was since
    deleted), and how: evaluated, stored_findings or unavailable. Null method: no earlier crawl."""

    crawl_id: uuid.UUID | None
    method: str | None
    # Counts of new, persisting and changed findings and of gone findings by state; null when
    # nothing was compared.
    changes: dict | None


class RecheckFailedOut(Schema):
    """A later check of the crawl that failed. It changed nothing: this run is still the crawl's
    result. The worker does not retry it with the same rule set; an admin can run it again."""

    at: datetime
    ruleset_version: str
    message: str


class RunOut(Schema):
    id: int
    # completed, failed, or preliminary: the pages a running crawl has read so far (see live),
    # replaced by the final run when the crawl ends
    status: str
    ruleset_version: str
    current_ruleset_version: str
    started_at: datetime
    finished_at: datetime
    message: str | None
    coverage: CoverageOut
    coverage_complete: bool
    # Rules by state and findings by severity and kind: counts only.
    summary: dict
    compared: ComparedOut
    recheck_failed: RecheckFailedOut | None
    live: LiveOut | None = None

    @classmethod
    def of(cls, run: TechnicalCheckRun) -> "RunOut":
        summary = dict(run.summary or {})
        changes = summary.pop("changes", None)
        basis = summary.pop("coverageBasis", None)
        live = summary.pop("live", None)
        failed = None
        if run.recheck_failed_at is not None:
            failed = RecheckFailedOut(
                at=run.recheck_failed_at,
                ruleset_version=run.recheck_failed_ruleset,
                message=run.recheck_failed_message,
            )
        return cls(
            id=run.id,
            status=run.status,
            ruleset_version=run.ruleset_version,
            current_ruleset_version=RULESET_VERSION,
            started_at=run.started_at,
            finished_at=run.finished_at,
            message=run.message,
            coverage=CoverageOut(state=run.crawl_coverage, reason=run.crawl_coverage_reason, basis=basis),
            coverage_complete=run.crawl_coverage == "complete",
            summary=summary,
            compared=ComparedOut(crawl_id=run.compared_crawl_id, method=run.comparison, changes=changes),
            recheck_failed=failed,
            live=LiveOut.of(live),
        )


class LinkCheckKindOut(Schema):
    """One kind of address the link and image checks request: external_link or image. Counted per
    address. requested = ok + redirected (works after a redirect) + broken + notVerifiable (an
    answer that does not prove anything, such as 403 or a timeout). notRequested: never requested,
    by reason: robots (the other site's robots.txt disallows it), robots_unreachable, host_limit,
    crawl_delay, refused_by_policy, host_refused, time_limit, not_reached or over_limit (beyond the
    crawl's limit of checks)."""

    kind: str
    found: int  # different addresses on the pages read
    requested: int
    ok: int
    redirected: int
    broken: int
    not_verifiable: int
    not_verifiable_reasons: dict[str, int]
    not_requested: int
    not_requested_reasons: dict[str, int]


class LinkChecksOut(Schema):
    """status: completed, running, failed, or null when the checks were not run. kinds is empty
    unless they completed."""

    status: str | None
    kinds: list[LinkCheckKindOut]


class ChecksOut(Schema):
    """state: completed, outdated (an older rule set; it is checked again when a worker is idle,
    and its results stay the crawl's results until a newer check completes; see run.recheckFailed),
    failed, pending, not_checked (pages removed before it was checked), crawl_not_finished, or
    preliminary (the results of the pages read so far while the crawl runs, replaced by the final
    results when it ends; see run.live). run and rules are null and empty when there is no run."""

    crawl_id: uuid.UUID
    state: str
    run: RunOut | None
    rules: list[RuleResultOut]
    # How the external links and images were checked, for the rules that depend on those checks.
    link_checks: LinkChecksOut


class FindingOut(Schema):
    """change: new, persisting or changed against the crawl compared when it was checked; null
    when it was not compared. previousOutcome (new findings only): what its subject was then:
    passed, not_checked, not_applicable, reported (part of another finding), not_seen or unknown."""

    id: int
    rule_id: str
    title: str | None
    group: str | None
    severity: str
    kind: str  # error or warning
    subject: str  # page, group, site or resource
    url: str | None
    crawl_url_id: int | None
    change: str | None
    previous_outcome: str | None
    first_seen: FirstSeenOut

    @classmethod
    def of(cls, f: TechnicalFinding) -> "FindingOut":
        rule = RULES.get(f.rule_id)
        return cls(
            id=f.id,
            rule_id=f.rule_id,
            title=rule.title if rule else None,
            group=rule.group if rule else None,
            severity=f.severity,
            kind=f.kind,
            subject=f.subject,
            url=f.url,
            crawl_url_id=f.crawl_url_id,
            change=f.change,
            previous_outcome=f.previous_outcome,
            first_seen=FirstSeenOut(crawl_id=f.first_seen_crawl_id, at=f.first_seen_at),
        )


class FindingDetailOut(FindingOut):
    evidence: dict
    # For changed findings: what changed (severity, kind, evidence with its earlier value).
    change_detail: dict | None
    compared_crawl_id: uuid.UUID | None
    rule: RuleOut | None

    @classmethod
    def detail(cls, f: TechnicalFinding, run: TechnicalCheckRun) -> "FindingDetailOut":
        rule = RULES.get(f.rule_id)
        return cls(
            **FindingOut.of(f).model_dump(),
            evidence=f.evidence or {},
            change_detail=f.change_detail,
            compared_crawl_id=run.compared_crawl_id,
            rule=RuleOut.of(rule) if rule else None,
        )


class FindingListOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
    preliminary: bool = False  # the findings so far of a running crawl
    coverage: CoverageOut
    total: int
    limit: int
    next_cursor: str | None
    items: list[FindingOut]


class PageFindingsOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
    preliminary: bool = False
    page_id: int
    crawl_url_id: int
    url: str
    # Groups are found through their evidence, which lists up to 50 pages: a page of a larger group
    # may be missing from it.
    groups_listed_only: bool = True
    items: list[FindingOut]


class ResolutionOut(Schema):
    """A finding of the compared crawl that this crawl did not report. state: resolved (checked
    again and passed), not_rechecked, no_longer_applies or superseded; reason says why when not
    resolved."""

    id: int
    rule_id: str
    title: str | None
    group: str | None
    severity: str
    kind: str
    subject: str
    url: str | None
    crawl_url_id: int | None  # the address in this crawl, when it has it
    state: str
    reason: str | None
    previous_crawl_id: uuid.UUID | None
    first_seen: FirstSeenOut

    @classmethod
    def of(cls, r: TechnicalFindingResolution) -> "ResolutionOut":
        rule = RULES.get(r.rule_id)
        return cls(
            id=r.id,
            rule_id=r.rule_id,
            title=rule.title if rule else None,
            group=rule.group if rule else None,
            severity=r.severity,
            kind=r.kind,
            subject=r.subject,
            url=r.url,
            crawl_url_id=r.crawl_url_id,
            state=r.state,
            reason=r.reason,
            previous_crawl_id=r.previous_crawl_id,
            first_seen=FirstSeenOut(crawl_id=r.first_seen_crawl_id, at=r.first_seen_at),
        )


class ResolutionDetailOut(ResolutionOut):
    evidence: dict  # its evidence in the compared crawl
    rule: RuleOut | None

    @classmethod
    def detail(cls, r: TechnicalFindingResolution) -> "ResolutionDetailOut":
        rule = RULES.get(r.rule_id)
        return cls(
            **ResolutionOut.of(r).model_dump(),
            evidence=r.evidence or {},
            rule=RuleOut.of(rule) if rule else None,
        )


class ResolutionListOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
    compared_crawl_id: uuid.UUID | None
    method: str | None
    total: int
    limit: int
    next_cursor: str | None
    items: list[ResolutionOut]


class CrawlRefOut(Schema):
    id: uuid.UUID
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    pinned: bool
    pages_removed: bool
    coverage: CrawlCoverageOut
    run_id: int
    ruleset_version: str


class ChangeItemOut(Schema):
    """One finding between the two crawls. change: new, persisting, changed or gone. For a gone
    finding, state is resolved, not_rechecked, no_longer_applies, superseded or undetermined (it
    could not be judged now), with reason. previousOutcome is given only for the stored comparison."""

    id: int
    finding_id: int | None  # in the target crawl
    base_finding_id: int | None  # in the base crawl, when known
    rule_id: str
    title: str | None
    severity: str
    kind: str
    subject: str
    url: str | None
    change: str | None
    changed_fields: list[str]
    previous_outcome: str | None
    first_seen: FirstSeenOut
    state: str | None
    reason: str | None

    @classmethod
    def of(cls, item: ChangeItem) -> "ChangeItemOut":
        rule = RULES.get(item.rule_id)
        return cls(
            id=item.id,
            finding_id=item.finding_id,
            base_finding_id=item.base_finding_id,
            rule_id=item.rule_id,
            title=rule.title if rule else None,
            severity=item.severity,
            kind=item.kind,
            subject=item.subject,
            url=item.url,
            change=item.change,
            changed_fields=item.changed_fields,
            previous_outcome=item.previous_outcome,
            first_seen=FirstSeenOut(crawl_id=item.first_seen_crawl_id, at=item.first_seen_at),
            state=item.state,
            reason=item.reason,
        )


class ChangesOut(Schema):
    """Findings between a base and a target crawl of a site. method: stored (the comparison made
    when the target was checked, against this same base) or computed (worked out now). complete is
    false when either crawl's coverage is not complete."""

    site_id: uuid.UUID
    base: CrawlRefOut
    target: CrawlRefOut
    base_chosen: str  # requested, pinned or previous
    method: str
    complete: bool
    notes: list[str]
    counts: dict
    change: str
    total: int
    limit: int
    next_cursor: str | None
    items: list[ChangeItemOut]
