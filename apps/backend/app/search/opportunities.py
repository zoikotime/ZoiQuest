"""Search opportunities: findings in stored evidence, each with what was found, why, the evidence, its
source and period, the calculation and thresholds, the limitations and a suggested action.

There is no score. Findings are ordered by their evidence class (measured by Search Console, then
imported from a customer's file, then from the user's own mappings) and by measured impressions.

Rules (version 2):
- unmapped_keyword: a keyword with no mapped page that has Search Console impressions, or a search
  volume stated by an imported file.
- unmapped_cluster: a cluster of three or more keywords, none of them mapped to a page.
- thin_topic: a main topic of five or more keywords with less than 20% of them mapped.
- duplicate_mapping: a keyword mapped to more than one page, or primary on more than one.
- multiple_pages: Search Console shows two or more of the property's pages for one of the project's
  keywords, each with at least 10% of its impressions.
- low_ctr: a keyword whose CTR is under half the median CTR of the property's own queries in the same
  position band (1-3, 4-10, 11-20). When the project has brand terms, brand queries are compared with
  brand queries and non-brand queries with non-brand queries (app.search.segments), since searchers
  looking for a brand click far more often; each finding names its baseline. A band of a baseline with
  fewer than ten queries is not judged, and the run says so. (Version 1 compared every query with
  every query.)
- page_two: a keyword whose average position is between 11 and 20.
- missing_query: a query Search Console measured for the linked property that is not in the project.
- topic_no_visibility: a main topic of five or more keywords none of which has Search Console
  impressions.

Nothing here claims what a website's pages contain: content can only be judged once Website
Intelligence provides it. A rule whose evidence is missing (no linked Search Console property, no
clustering run) is not run, and the run says so.
"""

import hashlib
import statistics
import uuid
from collections import defaultdict
from datetime import date

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import (
    AuditEvent,
    SearchCluster,
    SearchClusterMember,
    SearchKeyword,
    SearchMetricObservation,
    SearchOpportunity,
    SearchPageMapping,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    User,
)
from app.search import gsc, segments
from app.search.common import audit, iso, latest_run, not_found, now
from app.search.performance import figures, linked_property, window

RULESET = 2
ALGORITHM = "opportunity-rules-v2"
KEEP_PER_KIND = 300
UNMAPPED_MIN_IMPRESSIONS = 10
UNMAPPED_MIN_VOLUME = 10
CLUSTER_MIN_SIZE = 3
TOPIC_MIN_KEYWORDS = 5
THIN_TOPIC_MAPPED_SHARE = 0.2
MULTI_PAGE_MIN_IMPRESSIONS = 50
MULTI_PAGE_MIN_SHARE = 0.1
LOW_CTR_MIN_IMPRESSIONS = 100
LOW_CTR_RATIO = 0.5
LOW_CTR_MIN_BAND_QUERIES = 10
BANDS = ((1.0, 3.0, "1-3"), (3.0, 10.0, "4-10"), (10.0, 20.0, "11-20"))
PAGE_TWO_MIN_IMPRESSIONS = 50
MISSING_MIN_IMPRESSIONS = 50
EVIDENCE_ORDER = {"measured": 0, "imported": 1, "mapping": 2}
# low_ctr's baselines: every query (no brand terms), or brand and non-brand queries apart.
BASELINE_WORDS = {
    "all": ("search", "searches"),
    "brand": ("brand search", "brand searches"),
    "non_brand": ("non-brand search", "non-brand searches"),
}

GSC_LIMITS = (
    "Search Console's figures are for these exact words, over the last 28 synced days. It leaves rare "
    "searches out of its lists."
)
MAPPING_LIMITS = (
    "Based on the page mappings entered in ZoiQuest. ZoiQuest has not read the website, so a page may "
    "already cover this without a mapping."
)


def _fingerprint(kind: str, key: str) -> str:
    return hashlib.sha256(f"{kind}|{key}".encode()).hexdigest()


def _band(position: float | None) -> str | None:
    if position is None:
        return None
    for low, high, name in BANDS:
        if low <= position <= high and not (name != "1-3" and position == low):
            return name
    return None


class Finder:
    def __init__(self, session: Session, project: SearchProject) -> None:
        self.session = session
        self.project = project
        self.found: dict[str, dict] = {}
        self.skipped: list[dict] = []
        self.counts: dict[str, int] = defaultdict(int)

    def add(self, kind: str, key: str, **fields) -> None:
        self.counts[kind] += 1
        fingerprint = _fingerprint(kind, key)
        self.found[fingerprint] = {"kind": kind, "fingerprint": fingerprint, **fields}

    def skip(self, kinds: list[str], reason: str) -> None:
        self.skipped.append({"rules": kinds, "reason": reason})


def _mapped_ids(session: Session, project: SearchProject) -> set[uuid.UUID]:
    return set(
        session.scalars(
            select(SearchPageMapping.keyword_id).where(
                SearchPageMapping.project_id == project.id, SearchPageMapping.removed_at.is_(None)
            )
        )
    )


def _gsc(session: Session, project: SearchProject):
    prop = linked_property(session, project)
    span = window(prop)
    return (prop, span) if prop is not None and span is not None else (None, None)


def _query_figures(session: Session, prop, span) -> dict[str, dict]:
    p = SearchPerformanceRow
    rows = session.execute(
        select(
            p.query_normalized,
            func.max(p.query),
            func.sum(p.clicks),
            func.sum(p.impressions),
            func.sum(p.position * p.impressions),
            func.sum(p.impressions),
        )
        .where(p.property_id == prop.id, p.grouping == "query", p.period_start.between(*span))
        .group_by(p.query_normalized)
    ).all()
    return {q: figures(c, i, w, n) | {"query": shown} for q, shown, c, i, w, n in rows}


def find(session: Session, project: SearchProject) -> Finder:
    finder = Finder(session, project)
    keywords = session.execute(
        select(SearchKeyword.id, SearchKeyword.text, SearchKeyword.normalized).where(
            SearchKeyword.project_id == project.id
        )
    ).all()
    text_of = {k.id: k.text for k in keywords}
    by_normalized = {k.normalized: k for k in keywords}
    mapped = _mapped_ids(session, project)
    prop, span = _gsc(session, project)
    queries = _query_figures(session, prop, span) if prop is not None else {}
    period = {"periodStart": span[0], "periodEnd": span[1]} if span else {}
    gsc_source = f"Google Search Console ({prop.site_url})" if prop is not None else None
    # A finding that uses the period's figures names the days of it Google may still revise.
    recent = gsc.recent_note(gsc.recent_days(session, prop.id, *span)) if prop is not None else None
    revisable = f" {recent}" if recent else ""
    gsc_limits = GSC_LIMITS + revisable

    # unmapped_keyword -------------------------------------------------------------------------
    volumes: dict[uuid.UUID, tuple] = {}
    for keyword_id, high, label, observed, collected in session.execute(
        select(
            SearchMetricObservation.keyword_id,
            SearchMetricObservation.value_high,
            SearchMetricObservation.source_label,
            SearchMetricObservation.observed_on,
            SearchMetricObservation.collected_at,
        )
        .where(
            SearchMetricObservation.organization_id == project.organization_id,  # its index
            SearchMetricObservation.project_id == project.id,
            SearchMetricObservation.metric == "search_volume",
            SearchMetricObservation.value_high.is_not(None),
        )
        .order_by(SearchMetricObservation.collected_at)
    ):
        volumes[keyword_id] = (float(high), label, observed, collected)  # the latest file wins the slot
    candidates = []
    for k in keywords:
        if k.id in mapped:
            continue
        measured = queries.get(k.normalized)
        volume = volumes.get(k.id)
        if measured and (measured["impressions"] or 0) >= UNMAPPED_MIN_IMPRESSIONS:
            candidates.append((0, -(measured["impressions"] or 0), k, measured, volume))
        elif volume and volume[0] >= UNMAPPED_MIN_VOLUME:
            candidates.append((1, -volume[0], k, None, volume))
    candidates.sort(key=lambda c: (c[0], c[1], c[2].normalized))
    for _, _, k, measured, volume in candidates[:KEEP_PER_KIND]:
        evidence = {"keywordId": str(k.id), "keyword": k.text}
        if measured:
            evidence["searchConsole"] = measured
        if volume:
            evidence["importedSearchVolume"] = {
                "value": volume[0],
                "statedBy": volume[1],
                "observedOn": iso(volume[2]),
                "importedAt": iso(volume[3]),
            }
        finder.add(
            "unmapped_keyword",
            str(k.id),
            subject={"keywordId": str(k.id), "keyword": k.text},
            title=f"No page is chosen for \u201c{k.text}\u201d yet",
            reason=(
                (
                    f"Your website was shown {measured['impressions']:,} times for this exact search in the "
                    "period, by Search Console's count, and none of your pages is mapped to it."
                )
                if measured
                else (
                    f"An imported file states a search volume of {volume[0]:,.0f} for it. If that is right, "
                    "people look for it, and none of your pages is mapped to it."
                )
            ),
            evidence=evidence,
            sources=[gsc_source] if measured else [f"Imported file ({volume[1] or 'source not stated'})"],
            calculation={
                "rule": "unmapped_keyword",
                "minImpressions": UNMAPPED_MIN_IMPRESSIONS,
                "minImportedVolume": UNMAPPED_MIN_VOLUME,
            },
            limitations=(
                gsc_limits
                if measured
                else "The search volume is as the imported file states it; ZoiQuest has not verified it."
            )
            + " "
            + MAPPING_LIMITS,
            suggested_action="Map it to the page that should rank for it. If you have none, plan a new page.",
            evidence_class="measured" if measured else "imported",
            impressions=measured["impressions"] if measured else None,
            **(period if measured else {}),
        )
    if len(candidates) > KEEP_PER_KIND:
        finder.skip(
            ["unmapped_keyword"],
            f"{len(candidates) - KEEP_PER_KIND} more were found; the top {KEEP_PER_KIND} are kept.",
        )

    # duplicate_mapping ------------------------------------------------------------------------
    pages_of: dict[uuid.UUID, list] = defaultdict(list)
    for keyword_id, url, role in session.execute(
        select(SearchPageMapping.keyword_id, SearchPageMapping.url, SearchPageMapping.role).where(
            SearchPageMapping.project_id == project.id, SearchPageMapping.removed_at.is_(None)
        )
    ):
        pages_of[keyword_id].append({"url": url, "role": role})
    for keyword_id, pages in sorted(pages_of.items(), key=lambda kv: text_of.get(kv[0], "")):
        if len({p["url"] for p in pages}) < 2:
            continue
        primaries = sum(1 for p in pages if p["role"] == "primary")
        text = text_of.get(keyword_id, "")
        finder.add(
            "duplicate_mapping",
            str(keyword_id),
            subject={"keywordId": str(keyword_id), "keyword": text},
            title=(
                f"\u201c{text}\u201d is the main keyword of {primaries} pages"
                if primaries > 1
                else f"\u201c{text}\u201d is mapped to {len(pages)} pages"
            ),
            reason="More than one of your pages is meant to rank for the same keyword, so they may compete "
            "with each other in the results.",
            evidence={"pages": pages},
            sources=["Page mappings in ZoiQuest"],
            calculation={"rule": "duplicate_mapping", "minPages": 2},
            limitations=MAPPING_LIMITS,
            suggested_action="Choose one page for the keyword, and map the others to related keywords.",
            evidence_class="mapping",
            impressions=None,
        )

    # unmapped_cluster -------------------------------------------------------------------------
    run = latest_run(session, project.id, "clustering")
    if run is None:
        finder.skip(["unmapped_cluster"], "Your keywords have not been grouped yet.")
    else:
        members: dict[uuid.UUID, list] = defaultdict(list)
        for cluster_id, keyword_id in session.execute(
            select(SearchClusterMember.cluster_id, SearchClusterMember.keyword_id).where(
                SearchClusterMember.run_id == run.id
            )
        ):
            members[cluster_id].append(keyword_id)
        clusters = session.scalars(select(SearchCluster).where(SearchCluster.run_id == run.id)).all()
        for c in sorted(clusters, key=lambda c: (-c.size, c.name)):
            ids = members.get(c.id, [])
            if len(ids) < CLUSTER_MIN_SIZE or any(i in mapped for i in ids):
                continue
            normalized_of = {k.id: k.normalized for k in keywords}
            # The keywords Search Console has rows for; when it has none, nothing was measured, which is
            # not 0 impressions.
            measured = [queries[n]["impressions"] for i in ids if (n := normalized_of.get(i)) in queries]
            impressions = sum(measured) if measured else None
            finder.add(
                "unmapped_cluster",
                str(c.id) if c.locked else f"lead:{c.lead_keyword_id}",
                subject={"clusterId": str(c.id), "cluster": c.name},
                title=f"No page is chosen for the group \u201c{c.name}\u201d ({len(ids)} keywords)",
                reason="None of the group's keywords is mapped to a page. One good page can often rank for "
                "a whole group of similar keywords.",
                evidence={
                    "clusterId": str(c.id),
                    "size": len(ids),
                    "keywords": [text_of[i] for i in ids[:10] if i in text_of],
                    "measuredImpressions": impressions,
                },
                sources=["Keyword groups of " + iso(run.finished_at)[:10], "Page mappings in ZoiQuest"]
                + ([gsc_source] if impressions else []),
                calculation={"rule": "unmapped_cluster", "minSize": CLUSTER_MIN_SIZE, "runId": str(run.id)},
                limitations=MAPPING_LIMITS
                + " Groups are made by the keywords' words, not by comparing search results."
                + (revisable if impressions else ""),
                suggested_action="Map the group's main keyword to the page that covers it, or plan one page "
                "for the whole group.",
                evidence_class="mapping",
                impressions=impressions,
                **(period if impressions else {}),
            )

    # thin_topic and topic_no_visibility ------------------------------------------------------
    from app.search.topics import coverage

    topics = coverage(session, project)
    if not topics:
        finder.skip(["thin_topic", "topic_no_visibility"], "No topics yet.")
    for t in topics:
        if t["keywords"] < TOPIC_MIN_KEYWORDS:
            continue
        share = t["mappedKeywords"] / t["keywords"]
        if share < THIN_TOPIC_MAPPED_SHARE:
            finder.add(
                "thin_topic",
                t["id"],
                subject={"topicId": t["id"], "topic": t["name"]},
                title=(
                    f"Few pages cover the topic \u201c{t['name']}\u201d: {t['mappedKeywords']} of "
                    f"{t['keywords']} keywords have one"
                ),
                reason=f"Less than {THIN_TOPIC_MAPPED_SHARE:.0%} of the topic's keywords are mapped to a "
                "page, so most of the topic may have no page of yours.",
                evidence={"keywords": t["keywords"], "mapped": t["mappedKeywords"], "share": round(share, 3)},
                sources=["Topics in ZoiQuest", "Page mappings in ZoiQuest"],
                calculation={
                    "rule": "thin_topic",
                    "minKeywords": TOPIC_MIN_KEYWORDS,
                    "mappedShareBelow": THIN_TOPIC_MAPPED_SHARE,
                },
                limitations=MAPPING_LIMITS
                + " Topics are groupings of the project's keywords, not measured demand.",
                suggested_action="Decide which of your pages cover this topic, and map its main keywords to "
                "them. Plan pages for what is left.",
                evidence_class="mapping",
                impressions=None,
            )
        if prop is not None and t["measuredKeywords"] == 0:
            finder.add(
                "topic_no_visibility",
                t["id"],
                subject={"topicId": t["id"], "topic": t["name"]},
                title=f"Your website is rarely or never seen for the topic \u201c{t['name']}\u201d",
                reason=f"Search Console lists none of the topic's {t['keywords']} keywords for the period, "
                "so your website was rarely or never shown for them.",
                evidence={"keywords": t["keywords"], "measuredKeywords": 0},
                sources=[gsc_source],
                calculation={"rule": "topic_no_visibility", "minKeywords": TOPIC_MIN_KEYWORDS},
                limitations=gsc_limits + " A search it does not list may still have been shown.",
                suggested_action="Check whether one of your pages covers this topic. If none does, plan one.",
                evidence_class="measured",
                impressions=0,
                **period,
            )

    # Search Console rules ---------------------------------------------------------------------
    gsc_rules = ["multiple_pages", "low_ctr", "page_two", "missing_query", "topic_no_visibility"]
    if prop is None:
        finder.skip(gsc_rules, "No Search Console property with synced data is linked to this project.")
        return finder
    p = SearchPerformanceRow
    split: dict[str, list] = defaultdict(list)
    for query, page, impressions, clicks in session.execute(
        select(p.query_normalized, p.page, func.sum(p.impressions), func.sum(p.clicks))
        .where(p.property_id == prop.id, p.grouping == "query_page", p.period_start.between(*span))
        .group_by(p.query_normalized, p.page)
    ):
        if query in by_normalized:
            split[query].append(
                {"page": page, "impressions": int(impressions or 0), "clicks": int(clicks or 0)}
            )
    for query, pages in sorted(split.items()):
        total = sum(x["impressions"] for x in pages)
        strong = [x for x in pages if total and x["impressions"] / total >= MULTI_PAGE_MIN_SHARE]
        if total < MULTI_PAGE_MIN_IMPRESSIONS or len(strong) < 2:
            continue
        k = by_normalized[query]
        finder.add(
            "multiple_pages",
            str(k.id),
            subject={"keywordId": str(k.id), "keyword": k.text},
            title=f"Google shows {len(strong)} of your pages for \u201c{k.text}\u201d",
            reason=f"Each of these pages had at least {MULTI_PAGE_MIN_SHARE:.0%} of the search's impressions "
            "in the period, so they may be competing with each other.",
            evidence={"impressions": total, "pages": sorted(strong, key=lambda x: -x["impressions"])},
            sources=[gsc_source],
            calculation={
                "rule": "multiple_pages",
                "minImpressions": MULTI_PAGE_MIN_IMPRESSIONS,
                "minShare": MULTI_PAGE_MIN_SHARE,
            },
            limitations=gsc_limits + " Several of your pages can appear for one search on purpose.",
            suggested_action="Decide which page should rank for it, and link to that page from the others.",
            evidence_class="measured",
            impressions=total,
            **period,
        )
    # low_ctr: medians per baseline and position band.
    brand_split = segments.brand_segments(list(project.brand_terms or []))
    brand_matcher = segments.Matcher(brand_split[:1]) if brand_split else None

    def baseline_of(normalized: str) -> str:
        if brand_matcher is None:
            return "all"
        return "brand" if brand_matcher.inside(normalized) else "non_brand"

    medians: dict[tuple[str, str], tuple[float, int]] = {}
    in_band: dict[tuple[str, str], list] = defaultdict(list)
    for normalized, values in queries.items():
        band = _band(values["position"])
        if band and (values["impressions"] or 0) >= LOW_CTR_MIN_IMPRESSIONS and values["ctr"] is not None:
            in_band[(baseline_of(normalized), band)].append(values["ctr"])
    for key, ctrs in in_band.items():
        if len(ctrs) >= LOW_CTR_MIN_BAND_QUERIES:
            medians[key] = (statistics.median(ctrs), len(ctrs))
    if not medians:
        finder.skip(
            ["low_ctr"],
            f"Too few searches to compare: it takes {LOW_CTR_MIN_BAND_QUERIES} with at least "
            f"{LOW_CTR_MIN_IMPRESSIONS} impressions each at similar positions.",
        )
    elif medians:
        for (baseline, band), ctrs in sorted(in_band.items()):
            if (baseline, band) not in medians:
                one, many = BASELINE_WORDS[baseline]
                finder.skip(
                    ["low_ctr"],
                    f"{len(ctrs)} {one if len(ctrs) == 1 else many} at positions {band} "
                    f"{'has' if len(ctrs) == 1 else 'have'} at least {LOW_CTR_MIN_IMPRESSIONS} impressions. "
                    f"It takes {LOW_CTR_MIN_BAND_QUERIES} to say what is usual there, so keywords among them "
                    "are not judged.",
                )
    no_brand_terms = (
        ""
        if brand_matcher is not None
        else " No brand names are set, so searches with and without your brand's name are compared together, "
        "although people looking for a brand usually click more often. Add your brand names in Settings."
    )
    for normalized, k in sorted(by_normalized.items()):
        values = queries.get(normalized)
        if not values:
            continue
        band = _band(values["position"])
        baseline = baseline_of(normalized)
        if (
            (baseline, band) in medians
            and (values["impressions"] or 0) >= LOW_CTR_MIN_IMPRESSIONS
            and values["ctr"] is not None
        ):
            median, size = medians[(baseline, band)]
            if values["ctr"] < median * LOW_CTR_RATIO:
                finder.add(
                    "low_ctr",
                    str(k.id),
                    subject={"keywordId": str(k.id), "keyword": k.text},
                    title=f"\u201c{k.text}\u201d is seen, but rarely clicked",
                    reason=(
                        f"Of the times it was shown, {values['ctr']:.1%} led to a click (its CTR). That is "
                        f"under half the median, {median:.1%}, of your {size} {BASELINE_WORDS[baseline][1]} "
                        f"at positions {band}."
                    ),
                    evidence={
                        "searchConsole": values,
                        "band": band,
                        "baseline": baseline,
                        "bandMedianCtr": round(median, 5),
                        "bandQueries": size,
                    },
                    sources=[gsc_source],
                    calculation={
                        "rule": "low_ctr",
                        "ratio": LOW_CTR_RATIO,
                        "minImpressions": LOW_CTR_MIN_IMPRESSIONS,
                        "minBandQueries": LOW_CTR_MIN_BAND_QUERIES,
                        "baseline": "brand and non-brand queries apart, by the brand names ("
                        f"{segments.MATCHING})"
                        if brand_matcher is not None
                        else "every query",
                        "ctr": "clicks / impressions (calculated)",
                        "position": "impression-weighted average of daily positions (calculated)",
                    },
                    limitations=gsc_limits
                    + " CTR also depends on search features ZoiQuest cannot see."
                    + no_brand_terms,
                    suggested_action="Improve the title and description of the page that ranks for it, so "
                    "that they answer this search.",
                    evidence_class="measured",
                    impressions=values["impressions"],
                    **period,
                )
        if (
            values["position"] is not None
            and 11 <= values["position"] <= 20
            and (values["impressions"] or 0) >= PAGE_TWO_MIN_IMPRESSIONS
        ):
            finder.add(
                "page_two",
                str(k.id),
                subject={"keywordId": str(k.id), "keyword": k.text},
                title=f"\u201c{k.text}\u201d is close to page one, at position {values['position']:.1f}",
                reason="Its average position over the period is on the second page of results (places 11 to "
                "20), where few people look.",
                evidence={"searchConsole": values},
                sources=[gsc_source],
                calculation={
                    "rule": "page_two",
                    "positionFrom": 11,
                    "positionTo": 20,
                    "minImpressions": PAGE_TWO_MIN_IMPRESSIONS,
                    "position": "impression-weighted average of daily positions (calculated)",
                },
                limitations=gsc_limits,
                suggested_action="Improve the page that ranks for it: answer the search more fully, and link "
                "to it from your other pages.",
                evidence_class="measured",
                impressions=values["impressions"],
                **period,
            )
    missing = [
        (normalized, values)
        for normalized, values in queries.items()
        if normalized not in by_normalized and (values["impressions"] or 0) >= MISSING_MIN_IMPRESSIONS
    ]
    missing.sort(key=lambda m: (-(m[1]["impressions"] or 0), m[0]))
    for normalized, values in missing[:KEEP_PER_KIND]:
        finder.add(
            "missing_query",
            normalized,
            subject={"query": values["query"]},
            title=f"You are shown for \u201c{values['query']}\u201d, but do not track it",
            reason=f"Your website was shown {values['impressions']:,} times for this search in the period, "
            "and it is not one of the project's keywords.",
            evidence={"searchConsole": values},
            sources=[gsc_source],
            calculation={"rule": "missing_query", "minImpressions": MISSING_MIN_IMPRESSIONS},
            limitations=gsc_limits + " The search may be in another language or market than the project's.",
            suggested_action="Add it to your keywords if it fits your business, then map it to a page.",
            evidence_class="measured",
            impressions=values["impressions"],
            **period,
        )
    return finder


def run(session: Session, access: OrgAccess, project: SearchProject) -> dict:
    started = now()
    finder = find(session, project)
    record = SearchRun(
        organization_id=project.organization_id,
        project_id=project.id,
        kind="opportunities",
        status="running",
        algorithm=ALGORITHM,
        params={"ruleset": RULESET},
        requested_by=access.principal.user.id,
        started_at=started,
    )
    session.add(record)
    session.flush()
    existing = {
        o.fingerprint: o
        for o in session.scalars(select(SearchOpportunity).where(SearchOpportunity.project_id == project.id))
    }
    at = now()
    new = updated = reopened = resolved = 0
    for fingerprint, fields in finder.found.items():
        values = {
            "kind": fields["kind"],
            "subject": fields["subject"],
            "title": fields["title"][:300],
            "reason": fields["reason"],
            "evidence": _json(fields["evidence"]),
            "sources": [s for s in fields["sources"] if s],
            "period_start": fields.get("periodStart"),
            "period_end": fields.get("periodEnd"),
            "calculation": fields["calculation"],
            "limitations": fields["limitations"],
            "suggested_action": fields["suggested_action"],
            "evidence_class": fields["evidence_class"],
            "impressions": fields.get("impressions"),
        }
        row = existing.get(fingerprint)
        if row is None:
            session.add(
                SearchOpportunity(
                    organization_id=project.organization_id,
                    project_id=project.id,
                    fingerprint=fingerprint,
                    first_run_id=record.id,
                    last_run_id=record.id,
                    first_seen_at=at,
                    last_seen_at=at,
                    **values,
                )
            )
            new += 1
            continue
        for key, value in values.items():
            setattr(row, key, value)
        row.last_run_id = record.id
        row.last_seen_at = at
        row.updated_at = at
        updated += 1
        if row.status == "resolved":
            row.status = "open"
            row.status_reason = f"Found again on {at.date().isoformat()}."
            row.status_changed_by = None
            row.status_changed_at = at
            reopened += 1
    for fingerprint, row in existing.items():
        if fingerprint not in finder.found and row.status in ("open", "accepted"):
            row.status = "resolved"
            row.status_reason = f"No longer found on {at.date().isoformat()}."
            row.status_changed_by = None
            row.status_changed_at = at
            row.updated_at = at
            resolved += 1
    record.status = "completed"
    record.finished_at = now()
    record.summary = {
        "found": dict(finder.counts),
        "new": new,
        "updated": updated,
        "reopened": reopened,
        "resolved": resolved,
        "skipped": finder.skipped,
    }
    audit(
        session,
        access,
        "opportunities.run",
        project_id=project.id,
        target_type="search_run",
        target_id=record.id,
        detail={"new": new, "updated": updated, "reopened": reopened, "resolved": resolved},
    )
    session.commit()
    return {"runId": str(record.id), **record.summary}


def _json(value):
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def out_opportunity(o: SearchOpportunity) -> dict:
    return {
        "id": str(o.id),
        "kind": o.kind,
        "title": o.title,
        "reason": o.reason,
        "subject": o.subject,
        "evidence": o.evidence,
        "sources": o.sources,
        "periodStart": iso(o.period_start),
        "periodEnd": iso(o.period_end),
        "calculation": o.calculation,
        "limitations": o.limitations,
        "suggestedAction": o.suggested_action,
        "evidenceClass": o.evidence_class,
        "impressions": o.impressions,
        "status": o.status,
        "statusReason": o.status_reason,
        "statusChangedAt": iso(o.status_changed_at),
        "firstSeenAt": iso(o.first_seen_at),
        "lastSeenAt": iso(o.last_seen_at),
    }


def list_opportunities(
    session: Session,
    project: SearchProject,
    *,
    status: str | None,
    kind: str | None,
    evidence_class: str | None,
    limit: int,
    offset: int,
) -> dict:
    o = SearchOpportunity
    conditions = [o.project_id == project.id]
    if status:
        conditions.append(o.status == status)
    if kind:
        conditions.append(o.kind == kind)
    if evidence_class:
        conditions.append(o.evidence_class == evidence_class)
    total = session.scalar(select(func.count()).where(*conditions)) or 0
    # The strongest evidence first, then the largest: by impressions, or by the search volume a file states.
    rank = case({"measured": 0, "imported": 1, "mapping": 2}, value=o.evidence_class, else_=3)
    volume = o.evidence["importedSearchVolume"]["value"].as_float()
    rows = session.scalars(
        select(o)
        .where(*conditions)
        .order_by(
            rank,
            o.impressions.desc().nulls_last(),
            volume.desc().nulls_last(),
            o.last_seen_at.desc(),
            o.title,
        )
        .limit(limit)
        .offset(offset)
    ).all()
    counts = dict(
        session.execute(
            select(o.status, func.count()).where(o.project_id == project.id).group_by(o.status)
        ).all()
    )
    kinds = dict(
        session.execute(
            select(o.kind, func.count())
            .where(o.project_id == project.id, o.status == "open")
            .group_by(o.kind)
        ).all()
    )
    last = session.scalar(
        select(SearchRun)
        .where(SearchRun.project_id == project.id, SearchRun.kind == "opportunities")
        .order_by(SearchRun.created_at.desc())
        .limit(1)
    )
    return {
        "items": [out_opportunity(r) for r in rows],
        "total": total,
        "byStatus": counts,
        "openByKind": kinds,
        "lastRun": {"id": str(last.id), "at": iso(last.finished_at), "summary": last.summary}
        if last
        else None,
        "ruleset": RULESET,
    }


def get_opportunity(session: Session, project: SearchProject, opportunity_id: uuid.UUID) -> SearchOpportunity:
    row = session.scalar(
        select(SearchOpportunity).where(
            SearchOpportunity.id == opportunity_id, SearchOpportunity.project_id == project.id
        )
    )
    if row is None:
        raise not_found()
    return row


def opportunity_detail(session: Session, project: SearchProject, row: SearchOpportunity) -> dict:
    history = session.execute(
        select(AuditEvent, User.display_name)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(
            AuditEvent.organization_id == project.organization_id,
            AuditEvent.target_type == "search_opportunity",
            AuditEvent.target_id == str(row.id),
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(30)
    ).all()
    return out_opportunity(row) | {
        "history": [
            {"action": e.action, "at": iso(e.created_at), "by": n, "detail": e.detail} for e, n in history
        ]
    }


def set_status(
    session: Session,
    access: OrgAccess,
    project: SearchProject,
    row: SearchOpportunity,
    status: str,
    reason: str | None,
) -> dict:
    if status == row.status:
        raise ApiError(409, "unchanged", f"The opportunity is already {status}.")
    before = row.status
    row.status = status
    row.status_reason = reason
    row.status_changed_by = access.principal.user.id
    row.status_changed_at = now()
    row.updated_at = now()
    audit(
        session,
        access,
        "opportunity.status_changed",
        project_id=project.id,
        target_type="search_opportunity",
        target_id=row.id,
        detail={"from": before, "to": status, "reason": reason},
    )
    session.commit()
    return opportunity_detail(session, project, row)
