"""Findings across crawls: what is new, what persists or changed, and what is gone and why.

A run is compared with the site's previous completed crawl of the same organization and mode,
started before the run's crawl. Cancelled and failed crawls are never the comparison base: what
they did not reach would look resolved.

The previous crawl is checked again from its stored facts with the current rules, in memory and
without contacting the site, so both sides are judged alike and the subject's earlier outcome is
known exactly. When its pages were removed by retention, its stored findings are compared instead:
a gone finding is still judged by this run's outcomes, but what a new finding's subject was before
is unknown. When neither is left, nothing is compared, and nothing is called new.

- new: not reported by the previous crawl. previous_outcome says what its subject was then.
- persisting: reported by both, with the same severity, kind and evidence.
- changed: reported by both, but the severity, kind or evidence differs (values that differ in
  every crawl, such as address ids and timings, are ignored, and so is the order of lists).

A previous finding this run did not report is:
- resolved: its subject was checked again and passed (for a group, every page of it was).
- not_rechecked: its subject was not checked, or is not in this crawl, so nothing is known. A
  single page of a rule across the whole site is not taken as resolved when the crawl's coverage is
  incomplete: a page the crawl did not reach could still cause it.
- no_longer_applies: the rule does not apply to its subject now (it redirects, is excluded, is not
  HTML, or no longer has what the rule is about). A page that answers with an error is not
  rechecked instead: its content could not be seen.
- superseded: its subject is now part of another finding of the same rule.

Nothing is resolved by absence alone.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.checks.context import CrawlContext, load
from app.checks.engine import RULES, Evaluation, Finding, evaluate, fingerprint
from app.models import Crawl, TechnicalCheckRun, TechnicalFinding
from app.storage.content_store import ContentStore

log = logging.getLogger("zoiquest.checks")

# Evidence values that differ in every crawl without anything changing on the site.
VOLATILE = frozenset({"crawlUrlId", "fetchedAt", "elapsedMs"})
NOT_IN_CRAWL = "not_in_crawl"
RULE_NOT_IN_RULESET = "rule_not_in_ruleset"
# The earlier finding was made by an older definition of its rule, and the revised rule can no
# longer say whether that finding was fixed.
RULE_CHANGED = "rule_changed"
MEMBERS_UNKNOWN = "members_unknown"
COVERAGE_INCOMPLETE = "coverage_incomplete"
PART_OF_ANOTHER = "part_of_another_finding"
# Not-applicable reasons that mean the page's content could not be seen: it answered with an error.
# A finding about its content is then not rechecked, not "no longer applies"; the error itself is
# reported by the rules about answers.
CONTENT_UNSEEN = frozenset({"http_error", "not_200"})


@dataclass
class Earlier:
    """A finding of the previous crawl."""

    rule_id: str
    severity: str
    kind: str
    subject: str
    url: str | None
    fingerprint: str
    evidence: dict
    members: tuple[str, ...] | None  # a group's pages; None when not all of them are known
    first_seen_crawl_id: uuid.UUID | None = None
    first_seen_at: datetime | None = None


@dataclass
class Previous:
    crawl_id: uuid.UUID
    started_at: datetime
    comparison: str  # evaluated, stored_findings or unavailable
    findings: dict[str, Earlier] = field(default_factory=dict)  # by fingerprint
    # rule id -> (subject, key) -> (outcome, reason); None when only stored findings were compared
    outcomes: dict[str, dict[tuple[str, str], tuple[str, str | None]]] | None = None
    # Evidence is compared only when both sides were produced by the same rules.
    evidence_comparable: bool = True
    # The rule set version that produced the stored findings, when only they were compared.
    ruleset_version: str | None = None


@dataclass
class Change:
    change: str
    previous_outcome: str | None
    detail: dict | None
    first_seen_crawl_id: uuid.UUID | None
    first_seen_at: datetime


@dataclass
class Resolution:
    earlier: Earlier
    state: str
    reason: str | None


@dataclass
class Comparison:
    previous: Previous | None
    changes: dict[str, Change]  # by the current finding's fingerprint
    resolutions: list[Resolution]

    def summary(self) -> dict | None:
        if self.previous is None or self.previous.comparison == "unavailable":
            return None
        counts = {"new": 0, "persisting": 0, "changed": 0}
        for change in self.changes.values():
            counts[change.change] += 1
        states = {"resolved": 0, "not_rechecked": 0, "no_longer_applies": 0, "superseded": 0}
        for resolution in self.resolutions:
            states[resolution.state] += 1
        return {
            "findings": counts,
            "gone": states,
            "evidenceCompared": self.previous.evidence_comparable,
        }


def previous_crawl(session: Session, crawl: Crawl) -> Crawl | None:
    """The site's latest completed crawl started before this one, of the same organization and
    mode. Its row is held with FOR SHARE, so retention cannot remove its pages while it is read."""
    started = func.coalesce(Crawl.started_at, Crawl.created_at)
    return session.scalar(
        select(Crawl)
        .where(
            Crawl.organization_id == crawl.organization_id,
            Crawl.mode == crawl.mode,
            Crawl.site_id == crawl.site_id,
            Crawl.status == "completed",
            Crawl.id != crawl.id,
            started < (crawl.started_at or crawl.created_at),
        )
        .order_by(started.desc(), Crawl.id.desc())
        .limit(1)
        .with_for_update(read=True)
    )


def load_previous(
    session: Session, crawl: Crawl, rules, store: ContentStore | None, ruleset_version: str
) -> Previous | None:
    earlier_crawl = previous_crawl(session, crawl)
    if earlier_crawl is None:
        return None
    started = earlier_crawl.started_at or earlier_crawl.created_at
    stored, stored_version = _stored_findings(session, earlier_crawl)
    if earlier_crawl.pages_removed_at is None:
        try:
            with session.begin_nested():
                context = load(session, earlier_crawl)
                context.store = store
                evaluations = evaluate(context, rules)
        except Exception:
            log.exception("The previous crawl %s could not be checked again for comparison", earlier_crawl.id)
        else:
            return evaluated(earlier_crawl.id, started, evaluations, stored)
    if stored_version is None:
        return Previous(earlier_crawl.id, started, "unavailable")
    previous = Previous(earlier_crawl.id, started, "stored_findings", findings=stored)
    previous.evidence_comparable = stored_version == ruleset_version
    previous.ruleset_version = stored_version
    return previous


def evaluated(
    crawl_id: uuid.UUID, started: datetime, evaluations: list[Evaluation], stored: dict[str, Earlier]
) -> Previous:
    """The previous crawl as the current rules judge it; when a finding was found then too, the
    first crawl known to report it comes from its stored finding."""
    previous = Previous(crawl_id, started, "evaluated")
    previous.outcomes = {ev.rule.id: ev.outcomes for ev in evaluations}
    for ev in evaluations:
        for f in ev.findings:
            before = stored.get(f.fingerprint)
            previous.findings[f.fingerprint] = Earlier(
                rule_id=ev.rule.id,
                severity=f.severity,
                kind=f.kind,
                subject=f.subject,
                url=f.url,
                fingerprint=f.fingerprint,
                evidence=f.evidence,
                members=f.members if f.subject == "group" else None,
                first_seen_crawl_id=before.first_seen_crawl_id if before else None,
                first_seen_at=before.first_seen_at if before else None,
            )
    return previous


def _stored_findings(session: Session, crawl: Crawl) -> tuple[dict[str, Earlier], str | None]:
    """The findings of the crawl's completed run, and its rule set version (None: no such run)."""
    run = session.scalar(
        select(TechnicalCheckRun).where(
            TechnicalCheckRun.crawl_id == crawl.id,
            TechnicalCheckRun.organization_id == crawl.organization_id,
            TechnicalCheckRun.mode == crawl.mode,
            TechnicalCheckRun.status == "completed",
        )
    )
    if run is None:
        return {}, None
    rows = session.scalars(
        select(TechnicalFinding).where(
            TechnicalFinding.run_id == run.id,
            TechnicalFinding.organization_id == crawl.organization_id,
            TechnicalFinding.mode == crawl.mode,
        )
    )
    return {
        row.fingerprint: Earlier(
            rule_id=row.rule_id,
            severity=row.severity,
            kind=row.kind,
            subject=row.subject,
            url=row.url,
            fingerprint=row.fingerprint,
            evidence=row.evidence,
            members=_members_from_evidence(row.evidence) if row.subject == "group" else None,
            first_seen_crawl_id=row.first_seen_crawl_id,
            first_seen_at=row.first_seen_at,
        )
        for row in rows
    }, run.ruleset_version


def _members_from_evidence(evidence: dict) -> tuple[str, ...] | None:
    """A stored group finding's pages, when its evidence lists all of them."""
    pages = evidence.get("pages")
    if not isinstance(pages, dict) or not isinstance(pages.get("items"), list):
        return None
    urls = [item.get("url") for item in pages["items"] if isinstance(item, dict)]
    if len(urls) != pages.get("total") or not all(isinstance(url, str) for url in urls):
        return None
    return tuple(urls)


def compare(
    crawl: Crawl,
    context: CrawlContext,
    evaluations: list[Evaluation],
    previous: Previous | None,
) -> Comparison:
    """Classifies this run's findings and the previous crawl's findings that are gone."""
    if previous is None or previous.comparison == "unavailable":
        return Comparison(previous, {}, [])
    started = crawl.started_at or crawl.created_at
    changes: dict[str, Change] = {}
    for ev in evaluations:
        for f in ev.findings:
            changes[f.fingerprint] = _change(ev.rule.id, f, previous, crawl.id, started)
    gone = [earlier for fp, earlier in previous.findings.items() if fp not in changes]
    resolutions = judge_gone(gone, evaluations, context, previous.ruleset_version)
    return Comparison(previous, changes, resolutions)


def judge_gone(
    gone: list[Earlier],
    evaluations: list[Evaluation],
    context: CrawlContext,
    earlier_version: str | None = None,
) -> list[Resolution]:
    """Why each earlier finding is not reported now, judged by this crawl's evaluations. A rule
    that was not evaluated this time (only some rules were run) says nothing: it is left out.

    earlier_version is the rule set that produced the earlier findings, when they are stored
    findings rather than the earlier crawl judged again by the current rules. A finding of a rule
    revised since then is not rechecked: the revised rule cannot say whether it was fixed."""
    current = {ev.rule.id: ev for ev in evaluations}
    by_fingerprint: dict[str, dict[str, tuple[str, str | None]]] = {}
    resolutions = []
    for earlier in gone:
        if earlier.rule_id in RULES and earlier.rule_id not in current:
            continue
        ev = current.get(earlier.rule_id)
        if ev is not None and ev.rule.id not in by_fingerprint:
            by_fingerprint[ev.rule.id] = {
                fingerprint(ev.rule.id, subject, key): value for (subject, key), value in ev.outcomes.items()
            }
        if ev is not None and revised_since(ev.rule, earlier_version):
            resolutions.append(Resolution(earlier, "not_rechecked", RULE_CHANGED))
            continue
        resolutions.append(_resolution(earlier, ev, by_fingerprint.get(earlier.rule_id, {}), context))
    return resolutions


def revised_since(rule, version: str | None) -> bool:
    """Whether the rule's definition changed in a rule set newer than version."""
    if version is None or not rule.revised:
        return False
    return any(_version_key(revised) > _version_key(version) for revised in rule.revised)


def _version_key(version: str) -> tuple[int, str]:
    return (int(version), "") if version.isdigit() else (0, version)


def _change(rule_id: str, f: Finding, previous: Previous, crawl_id: uuid.UUID, started: datetime) -> Change:
    earlier = previous.findings.get(f.fingerprint)
    if earlier is None:
        return Change("new", _previous_outcome(rule_id, f, previous), None, crawl_id, started)
    detail: dict = {}
    if earlier.severity != f.severity:
        detail["severity"] = {"from": earlier.severity, "to": f.severity}
    if earlier.kind != f.kind:
        detail["kind"] = {"from": earlier.kind, "to": f.kind}
    if previous.evidence_comparable and comparable(earlier.evidence) != comparable(f.evidence):
        detail["evidence"] = {"from": earlier.evidence}
    if earlier.first_seen_at is not None:
        first_id, first_at = earlier.first_seen_crawl_id, earlier.first_seen_at
    else:
        first_id, first_at = previous.crawl_id, previous.started_at
    return Change("changed" if detail else "persisting", None, detail or None, first_id, first_at)


def _previous_outcome(rule_id: str, f: Finding, previous: Previous) -> str:
    if previous.outcomes is None:
        return "unknown"
    outcomes = previous.outcomes.get(rule_id)
    if outcomes is None:
        return "not_seen"
    if f.subject == "group":
        return _combined([outcomes.get(("page", url)) for url in f.members])
    return _name(outcomes.get((f.subject, f.key)))


def _name(outcome: tuple[str, str | None] | None) -> str:
    """The outcome's name; a page whose content could not be seen counts as not checked."""
    if outcome is None:
        return "not_seen"
    if outcome[0] == "not_applicable" and outcome[1] in CONTENT_UNSEEN:
        return "not_checked"
    return outcome[0]


def _combined(outcomes: list[tuple[str, str | None] | None]) -> str:
    """One outcome for a group's pages: reported or unchecked pages decide before passed ones."""
    names = {_name(outcome) for outcome in outcomes}
    for name in ("reported", "not_seen", "not_checked", "passed"):
        if name in names:
            return name
    return "not_applicable"


def _resolution(
    earlier: Earlier,
    ev: Evaluation | None,
    by_fingerprint: dict[str, tuple[str, str | None]],
    context: CrawlContext,
) -> Resolution:
    if ev is None:
        return Resolution(earlier, "not_rechecked", RULE_NOT_IN_RULESET)
    if earlier.subject == "group":
        if earlier.members is None:
            return Resolution(earlier, "not_rechecked", MEMBERS_UNKNOWN)
        return _group_resolution(earlier, [ev.outcomes.get(("page", url)) for url in earlier.members])
    outcome = by_fingerprint.get(earlier.fingerprint)
    if outcome is None:
        return Resolution(earlier, "not_rechecked", NOT_IN_CRAWL)
    name, reason = outcome
    if name == "passed":
        if ev.rule.site_wide and not context.coverage_complete:
            return Resolution(earlier, "not_rechecked", COVERAGE_INCOMPLETE)
        return Resolution(earlier, "resolved", None)
    if name == "not_checked":
        return Resolution(earlier, "not_rechecked", reason or "unknown")
    if name == "not_applicable":
        if reason in CONTENT_UNSEEN:
            return Resolution(earlier, "not_rechecked", reason)
        return Resolution(earlier, "no_longer_applies", reason or "unknown")
    return Resolution(earlier, "superseded", PART_OF_ANOTHER)


def _group_resolution(earlier: Earlier, outcomes: list[tuple[str, str | None] | None]) -> Resolution:
    """A group is resolved when every page of it was checked again and none of them is reported;
    a page now part of another finding supersedes it, and a page not checked leaves it unknown."""
    if any(outcome is not None and outcome[0] == "reported" for outcome in outcomes):
        return Resolution(earlier, "superseded", PART_OF_ANOTHER)
    for outcome in outcomes:
        if outcome is None:
            return Resolution(earlier, "not_rechecked", NOT_IN_CRAWL)
        if outcome[0] == "not_checked":
            return Resolution(earlier, "not_rechecked", outcome[1] or "unknown")
        if outcome[0] == "not_applicable" and outcome[1] in CONTENT_UNSEEN:
            return Resolution(earlier, "not_rechecked", outcome[1])
    if not outcomes:
        return Resolution(earlier, "not_rechecked", MEMBERS_UNKNOWN)
    if any(outcome[0] == "passed" for outcome in outcomes):
        return Resolution(earlier, "resolved", None)
    return Resolution(earlier, "no_longer_applies", outcomes[0][1] or "unknown")


def comparable(evidence) -> str:
    """Evidence in a form that ignores per-crawl values and the order of lists."""
    return json.dumps(_canonical(evidence), sort_keys=True, default=str)


def _canonical(value):
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items() if key not in VOLATILE}
    if isinstance(value, list | tuple):
        return sorted(
            (_canonical(item) for item in value),
            key=lambda item: json.dumps(item, sort_keys=True, default=str),
        )
    return value
