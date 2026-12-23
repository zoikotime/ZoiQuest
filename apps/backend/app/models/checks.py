"""Technical checks of a crawl: one run per crawl, a result for each rule, and the findings.

A run reads only what its crawl stored; it never contacts the site. Each rule result counts its
subjects (addresses, groups of pages, or the site) as passed, errors, warnings or not checked, and
separately the addresses the rule does not apply to. A rule that could not look at everything it
should have is never recorded as passed.

Every row carries its organization and mode, and composite foreign keys tie it to a run (and a
run to a crawl) of the same organization and mode, as for stored pages.

A run is compared with the site's previous completed crawl of the same organization and mode: each
finding is new, persisting or changed, and each finding of the previous crawl that is gone is
recorded as resolved (checked again and passed), not rechecked, no longer applying, or superseded
(its subject is now part of another finding of the rule). Runs stored
before this comparison existed have NULL in these columns: unknown, never "new". A reference to a
crawl becomes NULL when retention deletes that crawl; what was compared stays recorded.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SEVERITIES = ("critical", "high", "medium", "low")
FINDING_KINDS = ("error", "warning")
# Rule states, as app.checks.engine defines them: passed, issues, incomplete (not everything could
# be checked, or the crawl did not reach the whole site), not_checked (nothing could be), and
# not_applicable (the rule applied to nothing in the crawl).
RULE_STATES = ("passed", "issues", "incomplete", "not_checked", "not_applicable")
RUN_STATUSES = ("completed", "failed")
FINDING_SUBJECTS = ("page", "group", "site", "resource")  # resource: robots.txt or a sitemap file
# How a run was compared with the previous crawl: evaluated (the previous crawl's stored facts were
# checked again with the current rules), stored_findings (its pages were gone, so its stored
# findings were used), unavailable (neither was left). NULL: there was no previous completed crawl.
COMPARISONS = ("evaluated", "stored_findings", "unavailable")
FINDING_CHANGES = ("new", "persisting", "changed")
# What the subject was in the previous crawl, for a new finding: passed, not_checked,
# not_applicable, reported (part of another finding of the rule), not_seen (the rule did not
# meet it), unknown (only stored findings could be compared).
PREVIOUS_OUTCOMES = ("passed", "not_checked", "not_applicable", "reported", "not_seen", "unknown")
RESOLUTION_STATES = ("resolved", "not_rechecked", "no_longer_applies", "superseded")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class TechnicalCheckRun(Base):
    __tablename__ = "technical_check_runs"
    __table_args__ = (
        UniqueConstraint("crawl_id"),  # one run per crawl; running again replaces it
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("id", "crawl_id", "organization_id", "mode"),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        # preliminary: the pages a running crawl has read so far (app.checks.live); the final run
        # replaces it when the crawl ends.
        CheckConstraint("status IN ('completed', 'failed', 'preliminary')", name="status"),
        ForeignKeyConstraint(
            ["crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            ondelete="CASCADE",
            name="fk_technical_check_runs_crawl",
        ),
        ForeignKeyConstraint(
            ["compared_crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            ondelete="SET NULL (compared_crawl_id)",
            name="fk_technical_check_runs_compared_crawl",
        ),
        CheckConstraint("comparison IS NULL OR " + _in("comparison", COMPARISONS), name="comparison"),
        # A failed re-check is noted on the completed run it left in place, all three facts or none.
        CheckConstraint(
            "(recheck_failed_at IS NULL) = (recheck_failed_ruleset IS NULL)"
            " AND (recheck_failed_at IS NULL) = (recheck_failed_message IS NULL)"
            " AND (recheck_failed_at IS NULL OR status = 'completed')",
            name="recheck_failed",
        ),
        Index("ix_technical_check_runs_site", "site_id", "finished_at"),
        Index("ix_technical_check_runs_compared_crawl", "compared_crawl_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    site_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"))
    crawl_id: Mapped[uuid.UUID]
    ruleset_version: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12))
    # The crawl's coverage when it was checked: rules across the whole site are complete only when
    # this is "complete".
    crawl_coverage: Mapped[str | None] = mapped_column(String(10))
    crawl_coverage_reason: Mapped[str | None] = mapped_column(String(40))
    # Totals over the rule results: rules by state, findings by severity and kind. Counts only.
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    message: Mapped[str | None] = mapped_column(String(500))
    # The previous completed crawl this run was compared with, and how (see COMPARISONS).
    compared_crawl_id: Mapped[uuid.UUID | None]
    comparison: Mapped[str | None] = mapped_column(String(20))
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The latest re-check of this completed run that failed: when, with which rule set, and why
    # (the kind of error only). The run's results stay the crawl's results; they are not changed.
    # Cleared when a re-check completes, since its run replaces this one.
    recheck_failed_at: Mapped[datetime | None]
    recheck_failed_ruleset: Mapped[str | None] = mapped_column(String(10))
    recheck_failed_message: Mapped[str | None] = mapped_column(String(500))


class TechnicalRuleResult(Base):
    __tablename__ = "technical_rule_results"
    __table_args__ = (
        UniqueConstraint("run_id", "rule_id"),
        CheckConstraint("severity IN ('critical', 'high', 'medium', 'low')", name="severity"),
        CheckConstraint(
            "state IN ('passed', 'issues', 'incomplete', 'not_checked', 'not_applicable')", name="state"
        ),
        CheckConstraint(
            "passed >= 0 AND errors >= 0 AND warnings >= 0 AND not_checked >= 0 AND not_applicable >= 0"
            " AND findings >= 0",
            name="counts",
        ),
        CheckConstraint("subjects = passed + errors + warnings + not_checked", name="subjects"),
        # The state must agree with the counts. A rule across the whole site may also be
        # incomplete when every subject was checked, because the crawl did not reach everything.
        CheckConstraint(
            "(state = 'issues') = (errors + warnings > 0)"
            " AND (findings > 0) = (errors + warnings > 0) AND findings <= errors + warnings"
            " AND (state <> 'passed' OR (not_checked = 0 AND subjects > 0))"
            " AND (state <> 'not_checked' OR (subjects > 0 AND subjects = not_checked))"
            " AND (state <> 'incomplete' OR (subjects > 0 AND (not_checked > 0 OR site_wide)))"
            " AND (state <> 'not_applicable' OR subjects = 0)",
            name="state_counts",
        ),
        ForeignKeyConstraint(
            ["run_id", "organization_id"],
            ["technical_check_runs.id", "technical_check_runs.organization_id"],
            ondelete="CASCADE",
            name="fk_technical_rule_results_run",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(BigInteger)
    organization_id: Mapped[uuid.UUID]
    rule_id: Mapped[str] = mapped_column(String(80))
    severity: Mapped[str] = mapped_column(String(10))
    site_wide: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String(20))
    subjects: Mapped[int]
    passed: Mapped[int]
    errors: Mapped[int]
    warnings: Mapped[int]
    not_checked: Mapped[int]
    not_applicable: Mapped[int]
    findings: Mapped[int]
    # reason code -> count
    not_checked_reasons: Mapped[dict] = mapped_column(JSONB, default=dict)
    not_applicable_reasons: Mapped[dict] = mapped_column(JSONB, default=dict)
    note: Mapped[str | None] = mapped_column(String(300))


class TechnicalFinding(Base):
    __tablename__ = "technical_findings"
    __table_args__ = (
        UniqueConstraint("run_id", "fingerprint"),
        CheckConstraint("severity IN ('critical', 'high', 'medium', 'low')", name="severity"),
        CheckConstraint("kind IN ('error', 'warning')", name="kind"),
        CheckConstraint("subject IN ('page', 'group', 'site', 'resource')", name="subject"),
        CheckConstraint("subject <> 'page' OR crawl_url_id IS NOT NULL", name="page_subject"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint"),
        ForeignKeyConstraint(
            ["run_id", "crawl_id", "organization_id", "mode"],
            [
                "technical_check_runs.id",
                "technical_check_runs.crawl_id",
                "technical_check_runs.organization_id",
                "technical_check_runs.mode",
            ],
            ondelete="CASCADE",
            name="fk_technical_findings_run",
        ),
        # The address must belong to the same crawl.
        ForeignKeyConstraint(
            ["crawl_url_id", "crawl_id"],
            ["crawl_urls.id", "crawl_urls.crawl_id"],
            ondelete="CASCADE",
            name="fk_technical_findings_crawl_url",
        ),
        ForeignKeyConstraint(
            ["first_seen_crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            ondelete="SET NULL (first_seen_crawl_id)",
            name="fk_technical_findings_first_seen_crawl",
        ),
        CheckConstraint("change IS NULL OR " + _in("change", FINDING_CHANGES), name="change"),
        CheckConstraint(
            "previous_outcome IS NULL OR (change = 'new' AND "
            + _in("previous_outcome", PREVIOUS_OUTCOMES)
            + ")",
            name="previous_outcome",
        ),
        CheckConstraint("(change IS NULL) = (first_seen_at IS NULL)", name="first_seen"),
        CheckConstraint(
            "(change = 'new') = (previous_outcome IS NOT NULL)"
            " AND (change_detail IS NULL OR change = 'changed')",
            name="change_fields",
        ),
        Index("ix_technical_findings_run", "run_id", "id"),
        Index("ix_technical_findings_run_rule", "run_id", "rule_id", "id"),
        Index("ix_technical_findings_crawl_url", "crawl_url_id"),
        Index("ix_technical_findings_first_seen_crawl", "first_seen_crawl_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(BigInteger)
    organization_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(10))
    crawl_id: Mapped[uuid.UUID]
    rule_id: Mapped[str] = mapped_column(String(80))
    severity: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(10))
    subject: Mapped[str] = mapped_column(String(10))
    crawl_url_id: Mapped[int | None] = mapped_column(BigInteger)  # the page, for page findings
    url: Mapped[str | None] = mapped_column(Text)  # the page's address, or a group's first page
    # The same rule and subject give the same fingerprint in every crawl, so findings can be
    # matched across crawls.
    fingerprint: Mapped[str] = mapped_column(String(64))
    # The values that triggered the finding. Capped in size; never page content.
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    # Compared with the previous crawl (NULL: not compared). new findings say what the subject was
    # before; changed findings say what changed (severity, kind, evidence and the earlier evidence).
    change: Mapped[str | None] = mapped_column(String(12))
    previous_outcome: Mapped[str | None] = mapped_column(String(20))
    change_detail: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    # The earliest crawl known to have reported it, carried along while consecutive crawls report
    # it; first_seen_at is that crawl's start and stays when the crawl is later deleted.
    first_seen_crawl_id: Mapped[uuid.UUID | None]
    first_seen_at: Mapped[datetime | None]


class TechnicalFindingResolution(Base):
    """A finding of the compared crawl that this run did not report, and why: resolved (its
    subject was checked again and passed), not_rechecked (it was not checked, or not in this crawl,
    so nothing is known), no_longer_applies (the rule does not apply to it now) or superseded (its
    subject is now part of another finding of the same rule). The finding's last evidence is
    copied from the compared crawl."""

    __tablename__ = "technical_finding_resolutions"
    __table_args__ = (
        UniqueConstraint("run_id", "fingerprint"),
        CheckConstraint("severity IN ('critical', 'high', 'medium', 'low')", name="severity"),
        CheckConstraint("kind IN ('error', 'warning')", name="kind"),
        CheckConstraint("subject IN ('page', 'group', 'site', 'resource')", name="subject"),
        CheckConstraint(_in("state", RESOLUTION_STATES), name="state"),
        CheckConstraint("(state = 'resolved') = (reason IS NULL)", name="reason"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint"),
        ForeignKeyConstraint(
            ["run_id", "crawl_id", "organization_id", "mode"],
            [
                "technical_check_runs.id",
                "technical_check_runs.crawl_id",
                "technical_check_runs.organization_id",
                "technical_check_runs.mode",
            ],
            ondelete="CASCADE",
            name="fk_technical_finding_resolutions_run",
        ),
        # The address in this run's crawl, when the crawl has it.
        ForeignKeyConstraint(
            ["crawl_url_id", "crawl_id"],
            ["crawl_urls.id", "crawl_urls.crawl_id"],
            ondelete="CASCADE",
            name="fk_technical_finding_resolutions_crawl_url",
        ),
        ForeignKeyConstraint(
            ["previous_crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            ondelete="SET NULL (previous_crawl_id)",
            name="fk_technical_finding_resolutions_previous_crawl",
        ),
        ForeignKeyConstraint(
            ["first_seen_crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            ondelete="SET NULL (first_seen_crawl_id)",
            name="fk_technical_finding_resolutions_first_seen_crawl",
        ),
        Index("ix_technical_finding_resolutions_run", "run_id", "id"),
        Index("ix_technical_finding_resolutions_crawl_url", "crawl_url_id"),
        Index("ix_technical_finding_resolutions_previous_crawl", "previous_crawl_id"),
        Index("ix_technical_finding_resolutions_first_seen_crawl", "first_seen_crawl_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(BigInteger)
    organization_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(10))
    crawl_id: Mapped[uuid.UUID]  # the run's crawl, where the finding is gone
    previous_crawl_id: Mapped[uuid.UUID | None]  # the compared crawl, which reported it
    rule_id: Mapped[str] = mapped_column(String(80))
    severity: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(10))
    subject: Mapped[str] = mapped_column(String(10))
    crawl_url_id: Mapped[int | None] = mapped_column(BigInteger)
    url: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(40))  # why not resolved, as a reason code
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)  # its evidence in the compared crawl
    first_seen_crawl_id: Mapped[uuid.UUID | None]
    first_seen_at: Mapped[datetime | None]
