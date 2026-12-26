"""How a crawl's external links and images were checked, from its stored link checks
(app.collection.verification): for each kind, how many different addresses the pages read contain,
how many were requested and what they answered, and why the others were not requested. Counted per
address, so a link on every page counts once. Nothing is estimated: an address the checks did not
reach is counted as not requested, with its reason.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collection.verification import EXTERNAL_LINK, IMAGE
from app.models import Crawl, LinkCheck, PageImage, PageLink, PageSnapshot

KINDS = (EXTERNAL_LINK, IMAGE)
# Requested, and what the answer was. not_checked addresses were never requested.
ANSWERED = ("ok", "redirected", "broken")
OVER_LIMIT = "over_limit"  # found on the pages read, beyond the crawl's limit of checks


def summarise(counts: list[tuple[str, str, str | None, int]], found: dict[str, int]) -> list[dict]:
    """counts: (kind, status, reason, addresses) from the stored checks; found: different addresses
    of each kind on the pages read. Addresses found but never stored were over the limit."""
    out = []
    for kind in KINDS:
        rows = [(status, reason, n) for k, status, reason, n in counts if k == kind]
        answered = {s: sum(n for status, _, n in rows if status == s) for s in ANSWERED}
        unverified: dict[str, int] = {}
        held_back: dict[str, int] = {}
        for status, reason, n in rows:
            if status == "not_verifiable":
                unverified[reason or "unknown"] = unverified.get(reason or "unknown", 0) + n
            elif status == "not_checked":
                held_back[reason or "unknown"] = held_back.get(reason or "unknown", 0) + n
        stored = sum(n for _, _, n in rows)
        over = max(found.get(kind, 0) - stored, 0)
        if over:
            held_back[OVER_LIMIT] = over
        requested = sum(answered.values()) + sum(unverified.values())
        out.append(
            {
                "kind": kind,
                "found": max(found.get(kind, 0), stored),
                "requested": requested,
                **answered,
                "not_verifiable": sum(unverified.values()),
                "not_verifiable_reasons": unverified,
                "not_requested": sum(held_back.values()),
                "not_requested_reasons": held_back,
            }
        )
    return out


def _found(session: Session, crawl: Crawl, model, column, *conditions) -> int:
    """Different addresses of one kind on the crawl's pages, as the checks choose them."""
    return (
        session.scalar(
            select(func.count(func.distinct(column)))
            .select_from(model)
            .join(
                PageSnapshot,
                (PageSnapshot.id == model.snapshot_id)
                & (PageSnapshot.organization_id == model.organization_id),
            )
            .where(
                PageSnapshot.crawl_id == crawl.id,
                PageSnapshot.organization_id == crawl.organization_id,
                *conditions,
            )
        )
        or 0
    )


def link_checks(session: Session, crawl: Crawl) -> dict:
    """The crawl's link and image checks. kinds is empty until the checks have completed: while they
    run, or when they failed or were not run, status says so."""
    status = (crawl.verification or {}).get("status")
    if status != "completed":
        return {"status": status, "kinds": []}
    counts = session.execute(
        select(LinkCheck.kind, LinkCheck.status, LinkCheck.reason, func.count())
        .where(LinkCheck.crawl_id == crawl.id, LinkCheck.organization_id == crawl.organization_id)
        .group_by(LinkCheck.kind, LinkCheck.status, LinkCheck.reason)
    ).all()
    found = {
        EXTERNAL_LINK: _found(session, crawl, PageLink, PageLink.target_url_id, PageLink.kind == "external"),
        IMAGE: _found(session, crawl, PageImage, PageImage.src_url_id),
    }
    return {"status": status, "kinds": summarise([tuple(c) for c in counts], found)}
