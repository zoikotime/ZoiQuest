"""Computes, stores and reads crawl analyses (app.analysis.engine).

The worker analyses a crawl right after its technical checks, and, when idle, crawls whose analysis
is missing or from an older VERSION. A failed analysis is stored as failed with a reason; it is
tried again only when VERSION changes or an administrator runs it again.

While a crawl runs, its analysis may be preliminary (app.checks.live): the pages read so far. It
never replaces a completed or failed analysis, and the final analysis replaces it.
"""

import logging
import time
import uuid
from collections.abc import Callable

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.analysis import VERSION, engine
from app.auth.identity import OrgAccess
from app.checks.context import load
from app.checks.runs import FINISHED, PRELIMINARY
from app.models import Crawl, CrawlAnalysis
from app.storage.content_store import ContentStore

log = logging.getLogger("zoiquest.analysis")


def analyse_crawl(
    session: Session, crawl_id: uuid.UUID, *, store: ContentStore | None = None, blocks_cache=None
):
    """Analyses one finished crawl whose pages are stored, replacing its earlier analysis. Returns
    the stored row, or None when the crawl is not finished or its pages were removed. blocks_cache
    holds pages' text already read (app.checks.content_text.BlockCache)."""
    crawl = session.get(Crawl, crawl_id)
    if crawl is None or crawl.status not in FINISHED or crawl.pages_removed_at is not None:
        return None
    started = time.monotonic()
    context = load(session, crawl)
    context.store = store
    context.blocks_cache = blocks_cache
    try:
        data, status, message = engine.analyse(context), "completed", None
    except Exception:
        log.exception("Analysis of crawl %s failed", crawl_id)
        session.rollback()
        data, status, message = None, "failed", "The analysis could not be completed."
    row = session.get(CrawlAnalysis, crawl_id) or CrawlAnalysis(
        crawl_id=crawl.id, organization_id=crawl.organization_id, mode=crawl.mode
    )
    row.version, row.status, row.message, row.data = VERSION, status, message, data
    row.elapsed_ms = round((time.monotonic() - started) * 1000)
    session.add(row)
    session.commit()
    log.info("Analysed crawl %s: %s in %s ms", crawl_id, status, row.elapsed_ms)
    return row


def pending(session: Session, limit: int = 1) -> list[uuid.UUID]:
    """Finished crawls with stored pages and no analysis of the current version, newest first."""
    return list(
        session.scalars(
            select(Crawl.id)
            .outerjoin(CrawlAnalysis, CrawlAnalysis.crawl_id == Crawl.id)
            .where(
                Crawl.status.in_(FINISHED),
                Crawl.pages_removed_at.is_(None),
                or_(
                    CrawlAnalysis.crawl_id.is_(None),
                    CrawlAnalysis.version != VERSION,
                    CrawlAnalysis.status == PRELIMINARY,  # never a finished crawl's analysis
                ),
            )
            .order_by(Crawl.finished_at.desc().nulls_last())
            .limit(limit)
        )
    )


def store_preliminary(session: Session, crawl, data: dict, elapsed_ms: int, live: dict) -> bool:
    """Stores a running crawl's preliminary analysis, with live (when, from how many pages); the
    caller commits, after app.checks.runs.store_preliminary. A completed or failed analysis is never
    replaced: False then."""
    values = {
        "crawl_id": crawl.id,
        "organization_id": crawl.organization_id,
        "mode": crawl.mode,
        "version": VERSION,
        "status": PRELIMINARY,
        "message": None,
        "data": {**data, "live": live},
        "elapsed_ms": elapsed_ms,
    }
    statement = insert(CrawlAnalysis).values(**values)
    statement = statement.on_conflict_do_update(
        index_elements=[CrawlAnalysis.crawl_id],
        set_={k: statement.excluded[k] for k in ("version", "status", "message", "data", "elapsed_ms")},
        where=CrawlAnalysis.status == PRELIMINARY,
    ).returning(CrawlAnalysis.crawl_id)
    return session.scalar(statement) is not None


def analyse_pending(sessions: Callable[[], Session], limit: int = 1, *, store=None) -> int:
    with sessions() as session:
        crawl_ids = pending(session, limit)
    done = 0
    for crawl_id in crawl_ids:
        with sessions() as session:
            if analyse_crawl(session, crawl_id, store=store) is not None:
                done += 1
    return done


def analysis_of(session: Session, access: OrgAccess, crawl: Crawl) -> CrawlAnalysis | None:
    return session.scalar(
        select(CrawlAnalysis).where(
            CrawlAnalysis.crawl_id == crawl.id, CrawlAnalysis.organization_id == access.organization.id
        )
    )


def state(crawl: Crawl, row: CrawlAnalysis | None) -> str:
    """crawl_not_finished, pending (finished, not analysed yet), not_available (its pages were
    removed before it was analysed), failed, outdated (an older VERSION: shown until it is analysed
    again), preliminary (the pages a running crawl has read so far, until its final analysis) or
    completed."""
    if row is not None and row.status == PRELIMINARY:
        return PRELIMINARY
    if row is None:
        if crawl.status not in FINISHED:
            return "crawl_not_finished"
        return "not_available" if crawl.pages_removed_at is not None else "pending"
    if row.status == "failed":
        return "failed"
    return "completed" if row.version == VERSION else "outdated"
