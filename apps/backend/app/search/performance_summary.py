"""The overview's performance summary: the latest period a project has figures for, the period before
it when the two can be compared, and which queries gained and lost.

Search Console comes first, when the project's linked property has synced days: the last 28 of them
against the 28 before, or half of what is synced, in whole weeks once there are seven days, so that
both periods hold the same weekdays. Otherwise the imported file whose figures are the latest is used,
against the latest file before it that can be compared: from the same source, with rows cut the same
way and a period of about the same length. A file with a row a day is split into two periods instead,
when no earlier file fits. Without such a pair the period's own figures are given, and the answer says
why nothing is compared. The comparison itself, and its rules, are app.search.period_comparison's.

The Performance page asks the same question for a source, a file or a period of its choice (Ask). A
chosen period is compared with as many days just before it, when the source has them; a whole file with
the file before it, as above.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import SearchGscProperty, SearchPerformanceRow, SearchProject
from app.search import gsc, performance, period_comparison
from app.search.common import iso

P = SearchPerformanceRow
ROWS = 5
# Two files' periods are about as long when the shorter has at least this share of the other's days: a
# month of 28 days and one of 31 are, a month and a quarter are not.
SAME_LENGTH = 0.8
# The period lengths offered, in days, when the source has that many: the default's own is added.
PRESETS = (7, 28, 90)
WHY = {
    "one_period": "There are figures for one period only, so there is no earlier one to compare with yet.",
    "no_comparable_file": "No other imported file covers an earlier period of about the same length, from "
    "the same source and with the same kind of rows, so nothing is compared.",
    "no_earlier_days": "There are not as many earlier days of figures just before this period, so nothing is "
    "compared. Choose a shorter or a later period to see what changed.",
    "not_stated": "The files state neither clicks nor impressions on their rows, so what gained and what "
    "lost cannot be worked out.",
}


@dataclass(frozen=True)
class Ask:
    """What the summary is asked about. Nothing asked: the latest figures, by the rules above."""

    source: str | None = None  # "gsc" or "import"
    import_id: uuid.UUID | None = None
    days: int | None = None  # the source's last so many days
    start: date | None = None
    end: date | None = None

    def period(self, first: date, last: date, source: str) -> tuple[date, date] | None:
        """The period asked for, within the source's data (first to last); None when none is."""
        if self.days is not None and (self.start or self.end):
            raise _invalid("Give either a number of days or a first and a last day, not both.")
        if self.days is not None:
            return max(first, last - timedelta(days=self.days - 1)), last
        if self.start is None and self.end is None:
            return None
        if self.start is None or self.end is None:
            raise _invalid("Give both the first and the last day of the period.")
        if self.start > self.end:
            raise _invalid("The period ends before it starts.")
        if self.start > last or self.end < first:
            raise _invalid(f"{source} has figures for {iso(first)} to {iso(last)}. Choose days within them.")
        return max(self.start, first), min(self.end, last)


def _invalid(message: str) -> ApiError:
    return ApiError(422, "invalid_request", message)


@dataclass(frozen=True)
class _File:
    id: uuid.UUID
    name: str
    source: str | None  # as declared
    shape: str
    committed_at: str
    first: date
    last: date
    daily: bool  # every row covers a single day

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


def _files(session: Session, project: SearchProject) -> list[_File]:
    listed = {uuid.UUID(f["id"]): f for f in performance.imports_with_performance(session, project)}
    if not listed:
        return []
    ranges = session.execute(
        select(
            P.import_id,
            func.min(P.period_start),
            func.max(P.period_end),
            func.bool_and(P.period_start == P.period_end),
        )
        .where(P.import_id.in_(list(listed)))
        .group_by(P.import_id)
    )
    files = []
    for import_id, first, last, daily in ranges:
        f = listed[import_id]
        about = (f["fileName"], f["declaredSource"], f["rowShape"], f["committedAt"])
        files.append(_File(import_id, *about, first, last, daily))
    return files


def _before(target: _File, files: list[_File]) -> _File | None:
    """The latest file the target can be compared with, if there is one."""

    def fits(f: _File) -> bool:
        named = [" ".join((s or "").split()).casefold() for s in (f.source, target.source)]
        return (
            f.last < target.first
            and f.shape == target.shape != "mixed"
            and not (all(named) and named[0] != named[1])
            and min(f.days, target.days) / max(f.days, target.days) >= SAME_LENGTH
        )

    return max((f for f in files if fits(f)), key=lambda f: (f.last, f.first, f.committed_at), default=None)


def _half(days: int) -> int:
    """How long each of two periods within so many days is: at most 28 days, in whole weeks from 7."""
    length = min(performance.DEFAULT_DAYS, days // 2)
    return length - length % 7 if length >= 7 else length


def _period(start: date, end: date) -> dict:
    return {"start": iso(start), "end": iso(end), "days": (end - start).days + 1}


def _file(f: _File | None) -> dict | None:
    return {"id": str(f.id), "fileName": f.name, "declaredSource": f.source} if f else None


@dataclass(frozen=True)
class _Chosen:
    """What the summary is about: a source's latest period, and the one before it when they compare."""

    source: str  # "gsc" or "import"
    prop: SearchGscProperty | None
    target: _File | None  # the file, when the source is one
    base: _File | None  # the file of the period before, which can be the same one
    start: date
    end: date
    before: tuple[date, date] | None  # None: nothing to compare with, and why says so
    why: str
    first: date  # the days the source has figures for
    last: date
    presets: tuple[int, ...]  # the period lengths to offer; none for a file with rows of many days

    @property
    def target_id(self) -> uuid.UUID | None:
        return self.target.id if self.target else None

    def about(self) -> dict:
        prop = self.prop if self.source == "gsc" else None
        return {
            "source": self.source,
            "property": {"id": str(prop.id), "siteUrl": prop.site_url} if prop else None,
            "import": _file(self.target),
            "previousImport": _file(self.base),
            "period": _period(self.start, self.end),
            "previousPeriod": _period(*self.before) if self.before else None,
            "minImpressions": period_comparison.DEFAULT_MIN_IMPRESSIONS,
        }

    def request(self) -> period_comparison.Request:
        return period_comparison.Request(
            source=self.source,
            base_import=self.base.id if self.base else None,
            target_import=self.target_id,
            base_start=self.before[0],
            base_end=self.before[1],
            target_start=self.start,
            target_end=self.end,
        )


def _choose(session: Session, project: SearchProject, ask: Ask = Ask()) -> _Chosen | str:  # noqa: B008
    """The period to show and the one it compares with; the reason, as a word, when there are no figures."""
    prop = performance.linked_property(session, project)
    synced = performance.window(prop) is not None
    source = ask.source or ("import" if ask.import_id or not synced else "gsc")
    target = base = None
    files: list[_File] = []
    if source == "gsc":
        if not synced:
            return "no_data" if prop else "not_linked"
        first, last, name = prop.synced_from, prop.synced_through, "Search Console"
    else:
        files = _files(session, project)
        listed = [f for f in files if ask.import_id in (None, f.id)]
        target = max(listed, key=lambda f: (f.last, f.first, f.committed_at), default=None)
        if target is None:
            return "no_import" if ask.source or ask.import_id else "no_performance"
        base = _before(target, files)
        first, last, name = target.first, target.last, target.name
    by_day = target is None or target.daily
    total = (last - first).days + 1

    def earlier(start: date, end: date) -> tuple[date, date] | None:
        """As many days just before a period, when the source has figures for them."""
        before = start - ((end - start) + timedelta(days=1)), start - timedelta(days=1)
        if before[0] < first or not by_day:
            return None
        return before if target is None or _has_rows(session, target.id, *before) else None

    # The period shown when none is asked for. Two days are the least a comparison needs from Search
    # Console, two whole weeks from a file.
    half = _half(total)
    start, end, before = first, last, (base.first, base.last) if base else None
    if before is None and by_day and half >= (1 if source == "gsc" else 7):
        start = last - timedelta(days=half - 1)
        before = earlier(start, last)
        start = start if before else first
    if before is None and source == "gsc":
        start = max(first, last - timedelta(days=performance.DEFAULT_DAYS - 1))
    presets = {n for n in (*PRESETS, (end - start).days + 1) if n <= total} if by_day and total > 1 else ()
    why = "one_period" if len(files) < 2 else "no_comparable_file"

    asked = ask.period(first, last, name)
    if asked is not None:
        start, end = asked
        if target is not None and not _has_rows(session, target.id, start, end):
            raise _invalid(
                f"{name} has no rows within {iso(start)} to {iso(end)}. Its rows cover {iso(first)} to "
                f"{iso(last)}, and a row is read only when the period holds every day it covers."
            )
        if base is not None and asked == (first, last):
            before = base.first, base.last
        else:
            base, before = None, earlier(start, end)
            why = "no_earlier_days" if by_day else why
    if before is not None and base is None:
        base = target
    return _Chosen(source, prop, target, base, start, end, before, why, first, last, tuple(sorted(presets)))


def summary(session: Session, project: SearchProject, ask: Ask = Ask()) -> dict:  # noqa: B008
    chosen = _choose(session, project, ask)
    if isinstance(chosen, str):
        source = ask.source or ("import" if ask.import_id else None)
        return {"available": False, "reason": chosen, "source": source}
    figures = performance.period_figures(
        session, project, chosen.source, chosen.target_id, chosen.start, chosen.end
    )
    data_range = {"start": iso(chosen.first), "end": iso(chosen.last)}
    out = {"available": True} | chosen.about() | figures
    out |= {"dataRange": data_range, "presets": list(chosen.presets)}
    if chosen.before is None:
        return out | _alone(session, project, chosen, out["totals"])
    found = period_comparison.highlights(session, project, chosen.request(), limit=ROWS)
    return (
        out
        | {k: v for k, v in found.items() if k != "totals"}
        | {
            "previousTotals": found["totals"][0],
            "comparison": {"available": True}
            if found["metric"]
            else {"available": False, "reason": "not_stated", "message": WHY["not_stated"]},
        }
    )


def _has_rows(session: Session, import_id: uuid.UUID, start: date, end: date) -> bool:
    return (
        session.scalar(
            select(P.id)
            .where(P.import_id == import_id, P.period_start >= start, P.period_end <= end)
            .limit(1)
        )
        is not None
    )


def keyword_change(session: Session, project: SearchProject, query: str) -> dict | None:
    """How one keyword (its normalized words) did in the periods the summary shows, judged by the same
    rules, so that a keyword's own page never says anything else about it than the overview does. None
    without any performance figures; message says why nothing is compared."""
    chosen = _choose(session, project)
    if isinstance(chosen, str):
        return None
    recent = None
    if chosen.source == "gsc":
        recent = gsc.recent_days(session, chosen.prop.id, chosen.start, chosen.end)
    out = chosen.about() | {"recentDays": recent, "message": None}
    if chosen.before is not None:
        moved = period_comparison.one(session, project, chosen.request(), query)
        return out | moved | ({} if moved["metric"] else {"message": WHY["not_stated"]})
    current = performance.query_figures(
        session, project, chosen.source, chosen.target_id, chosen.start, chosen.end, query
    )
    nothing = dict.fromkeys(("metric", "change", "previous", "difference", "percentChange"))
    return out | nothing | {"current": current, "message": WHY[chosen.why]}


def _alone(session: Session, project: SearchProject, chosen: _Chosen, totals: dict) -> dict:
    """One period by itself: its largest queries, and why nothing is compared."""
    metric = next((m for m in ("clicks", "impressions") if totals["stated"][m]), None)
    top = []
    if metric is not None:
        rows = performance.report(
            session,
            project,
            source=chosen.source,
            import_id=chosen.target_id,
            grouping="query",
            start=chosen.start,
            end=chosen.end,
            q=None,
            sort=metric,
            descending=True,
            limit=ROWS,
            offset=0,
        )["rows"]
        figures = ("rows", "clicks", "impressions", "ctr", "position", "stated")
        top = [
            {
                "label": r["key"],
                "keywordId": r["keywordId"],
                "current": {f: r[f] for f in figures},
                "previous": None,
                "difference": None,
                "percentChange": None,
            }
            for r in rows
            if (r[metric] or 0) > 0
        ]
    return {
        "metric": metric,
        "previousTotals": None,
        "difference": None,
        "percentChange": None,
        "counts": None,
        "top": top,
        "improving": [],
        "declining": [],
        "comparison": {"available": False, "reason": chosen.why, "message": WHY[chosen.why]},
    }
