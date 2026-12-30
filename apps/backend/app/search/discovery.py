"""Keyword discovery from seeds, with no outside data source.

Each candidate names the method that produced it:
- modifiers: the seed with words people commonly add (best, price, near me, for beginners). English only.
- questions: question patterns around the seed (how to choose, where to buy). English only.
- word_order: the seed reordered around "for", "in", "of", "on" or "near" ("shoes for women" gives
  "women shoes").
- context: the seed with the brand, category or website name the user gave.
- related: keywords of the organization's other research projects, and queries the organization's own
  Search Console properties measured, that share a word with a seed and are similar to it.

Generated candidates are patterns, not observed searches: nothing here says anyone searches for them,
and the console labels them so. Related candidates keep their real source: another project's keyword
(with its own origin) or a query Search Console measured, with its impressions and period.
"""

import re
import uuid
from datetime import timedelta

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import SearchGscProperty, SearchKeyword, SearchPerformanceRow, SearchProject, SearchRun
from app.search import gsc
from app.search import keywords as kw
from app.search import text as kt
from app.search.common import audit, escape_like, iso, not_found, now
from app.search.schemas import DiscoverIn
from app.search.settings import get_search_settings

ALGORITHM = "discovery-patterns-v1"
RELATED_MIN_SIMILARITY = 0.3
PREFIXES = ("best", "top", "cheap", "affordable", "buy", "free", "professional")
SUFFIXES = (
    "reviews",
    "price",
    "cost",
    "near me",
    "online",
    "for beginners",
    "for sale",
    "alternatives",
    "ideas",
    "tips",
    "guide",
    "comparison",
    "deals",
    "brands",
)
QUESTIONS = (
    "how to choose {seed}",
    "how to use {seed}",
    "where to buy {seed}",
    "what {is} {seed}",
    "what {is} the best {seed}",
    "{is_cap} {seed} worth it",
    "how much {does} {seed} cost",
    "which {seed} {is} best",
    "how {does} {seed} work",
)
REORDER_WORDS = ("for", "in", "of", "on", "near")
METHOD_ORDER = ("related", "modifiers", "questions", "word_order", "context")


def _plural(seed: str) -> bool:
    last = seed.split(" ")[-1]
    return last.endswith("s") and not last.endswith(("ss", "us", "is"))


def _modifiers(seed: str, year: int) -> list[str]:
    words = set(seed.split(" "))
    out = [f"{p} {seed}" for p in PREFIXES if p not in words]
    out += [f"{seed} {s}" for s in SUFFIXES if s.split(" ")[-1] not in words]
    out.append(f"{seed} {year}")
    return out


def _questions(seed: str) -> list[str]:
    plural = _plural(seed)
    values = {
        "is": "are" if plural else "is",
        "is_cap": "are" if plural else "is",
        "does": "do" if plural else "does",
    }
    return [pattern.format(seed=seed, **values) for pattern in QUESTIONS]


def _word_order(seed: str) -> list[str]:
    words = seed.split(" ")
    out = []
    for index, word in enumerate(words):
        if word in REORDER_WORDS and 0 < index < len(words) - 1:
            before, after = words[:index], words[index + 1 :]
            if len(before) + len(after) <= 5:
                out.append(" ".join(after + before))
    return out


def _site_name(website: str | None) -> str | None:
    if not website:
        return None
    host = re.sub(r"^https?://", "", website).split("/")[0].split(":")[0].lower()
    host = host.removeprefix("www.")
    name = host.split(".")[0]
    return name if len(name) >= 2 else None


def _context(seed: str, brands: list[str], category: str | None, site: str | None) -> list[tuple[str, dict]]:
    out = []
    words = set(seed.split(" "))
    for brand in brands:
        b = kt.normalize(brand)
        if b and b not in seed:
            out.append((f"{b} {seed}", {"context": "brand", "value": brand}))
            out.append((f"{b} {seed} reviews", {"context": "brand", "value": brand}))
    if category:
        c = kt.normalize(category)
        if c and not set(c.split(" ")) <= words:
            out.append((f"{c} {seed}", {"context": "category", "value": category}))
    if site and not brands and site not in words:
        out.append((f"{site} {seed}", {"context": "website", "value": site}))
    return out


def _related_dataset(session: Session, project: SearchProject, seeds: list[str], language: str) -> list[dict]:
    """Keywords of the organization's other projects that are similar to a seed."""
    found: dict[str, dict] = {}
    for seed in seeds:
        words = sorted(kt.content_tokens(seed, language), key=len, reverse=True)[:3]
        for word in words:
            if len(word) < 3:
                continue
            rows = session.execute(
                select(SearchKeyword, SearchProject.name)
                .join(SearchProject, SearchProject.id == SearchKeyword.project_id)
                .where(
                    SearchKeyword.organization_id == project.organization_id,
                    SearchKeyword.project_id != project.id,
                    SearchKeyword.language == language,
                    SearchKeyword.normalized.ilike(f"%{escape_like(word)}%", escape="\\"),
                )
                .limit(300)
            ).all()
            for keyword, project_name in rows:
                similarity = kt.pair_similarity(seed, keyword.normalized, language)
                if similarity < RELATED_MIN_SIMILARITY or keyword.normalized == seed:
                    continue
                current = found.get(keyword.normalized)
                if current is None or similarity > current["similarity"]:
                    found[keyword.normalized] = {
                        "text": keyword.text,
                        "normalized": keyword.normalized,
                        "method": "related",
                        "seed": seed,
                        "origin": keyword.origin,
                        "similarity": similarity,
                        "provenance": {
                            "source": "dataset",
                            "projectId": str(keyword.project_id),
                            "projectName": project_name,
                            "keywordId": str(keyword.id),
                            "sourceOrigin": keyword.origin,
                        },
                    }
    return sorted(found.values(), key=lambda c: (-c["similarity"], c["normalized"]))


def _related_gsc(session: Session, project: SearchProject, seeds: list[str], language: str) -> list[dict]:
    """Queries measured by the organization's selected Search Console properties in their last 90
    synced days that are similar to a seed, with their impressions and clicks."""
    props = session.scalars(
        select(SearchGscProperty).where(
            SearchGscProperty.organization_id == project.organization_id,
            SearchGscProperty.selected.is_(True),
            SearchGscProperty.synced_through.is_not(None),
        )
    ).all()
    found: dict[str, dict] = {}
    p = SearchPerformanceRow
    for prop in props:
        end = prop.synced_through
        start = max(end - timedelta(days=89), prop.synced_from or end)
        recent = gsc.recent_days(session, prop.id, start, end)
        for seed in seeds:
            for word in sorted(kt.content_tokens(seed, language), key=len, reverse=True)[:3]:
                if len(word) < 3:
                    continue
                rows = session.execute(
                    select(p.query_normalized, func.max(p.query), func.sum(p.impressions), func.sum(p.clicks))
                    .where(
                        p.property_id == prop.id,
                        p.grouping == "query",
                        p.period_start.between(start, end),
                        p.query_normalized.ilike(f"%{escape_like(word)}%", escape="\\"),
                    )
                    .group_by(p.query_normalized)
                    .order_by(func.sum(p.impressions).desc())
                    .limit(300)
                ).all()
                for normalized, query, impressions, clicks in rows:
                    similarity = kt.pair_similarity(seed, normalized, language)
                    if similarity < RELATED_MIN_SIMILARITY or normalized == seed:
                        continue
                    current = found.get(normalized)
                    if current is None or (impressions or 0) > current["provenance"]["impressions"]:
                        found[normalized] = {
                            "text": query,
                            "normalized": normalized,
                            "method": "related",
                            "seed": seed,
                            "origin": "gsc",
                            "similarity": similarity,
                            "provenance": {
                                "source": "gsc",
                                "propertyId": str(prop.id),
                                "siteUrl": prop.site_url,
                                "impressions": int(impressions or 0),
                                "clicks": int(clicks or 0),
                                "periodStart": iso(start),
                                "periodEnd": iso(end),
                                "recentDays": recent,
                            },
                        }
    return sorted(found.values(), key=lambda c: (-c["provenance"]["impressions"], c["normalized"]))


def _mark_existing(
    session: Session, project: SearchProject, candidates: list[dict], country: str, language: str
) -> None:
    """Flags candidates already in the project, or variants of a keyword in it."""
    if not candidates:
        return
    keys = [(c["normalized"], country, language) for c in candidates]
    existing: dict[str, str] = {}
    for start in range(0, len(keys), 1000):
        for normalized, keyword_id in session.execute(
            select(SearchKeyword.normalized, SearchKeyword.id).where(
                SearchKeyword.project_id == project.id,
                tuple_(SearchKeyword.normalized, SearchKeyword.country, SearchKeyword.language).in_(
                    keys[start : start + 1000]
                ),
            )
        ):
            existing[normalized] = str(keyword_id)
    variant_keys = {kt.variant_key(c["normalized"], language) for c in candidates}
    variants: dict[str, dict] = {}
    keys_list = list(variant_keys)
    for start in range(0, len(keys_list), 1000):
        for key, keyword_id, text in session.execute(
            select(SearchKeyword.variant_key, SearchKeyword.id, SearchKeyword.text).where(
                SearchKeyword.project_id == project.id,
                SearchKeyword.variant_key.in_(keys_list[start : start + 1000]),
            )
        ):
            variants.setdefault(key, {"id": str(keyword_id), "text": text})
    for c in candidates:
        c["inProject"] = c["normalized"] in existing
        c["keywordId"] = existing.get(c["normalized"])
        variant = variants.get(kt.variant_key(c["normalized"], language))
        c["variantOf"] = variant if variant and not c["inProject"] else None


def discover(session: Session, access: OrgAccess, project: SearchProject, body: DiscoverIn) -> dict:
    settings = get_search_settings()
    language = body.language or project.language
    country = body.country if body.country is not None else (project.country or "")
    seeds: list[str] = []
    invalid = []
    for raw in body.seeds:
        prepared = kw.prepare(raw, language)
        if isinstance(prepared, str):
            invalid.append({"text": raw[:300], "reason": prepared})
        elif prepared.normalized not in seeds:
            seeds.append(prepared.normalized)
    if not seeds:
        first = invalid[0]
        raise ApiError(
            422, "invalid_seeds", f"None of these can be a keyword. “{first['text']}”: {first['reason']}"
        )
    methods = set(body.methods)
    english = language == "en"
    brands = [body.brand] if body.brand else list(project.brand_terms or [])
    site = _site_name(body.website or project.site_url)
    year = now().year
    generated: list[tuple[str, str, str, dict]] = []  # text, method, seed, extra provenance
    for seed in seeds:
        if "modifiers" in methods and english:
            generated += [(t, "modifiers", seed, {}) for t in _modifiers(seed, year)]
        if "questions" in methods and english:
            generated += [(t, "questions", seed, {}) for t in _questions(seed)]
        if "word_order" in methods:
            generated += [(t, "word_order", seed, {}) for t in _word_order(seed)]
        if "context" in methods:
            generated += [
                (t, "context", seed, extra) for t, extra in _context(seed, brands, body.category, site)
            ]
    candidates: dict[str, dict] = {}
    if "related" in methods:
        for c in _related_gsc(session, project, seeds, language) + _related_dataset(
            session, project, seeds, language
        ):
            candidates.setdefault(c["normalized"], c)
    for text, method, seed, extra in generated:
        prepared = kw.prepare(text, language)
        if isinstance(prepared, str) or prepared.normalized in seeds:
            continue
        candidates.setdefault(
            prepared.normalized,
            {
                "text": prepared.text,
                "normalized": prepared.normalized,
                "method": method,
                "seed": seed,
                "origin": "generated",
                "similarity": None,
                "provenance": {"source": "generated", "pattern": method, **extra},
            },
        )
    # The seeds themselves are candidates too, as typed by the user.
    seed_candidates = [
        {
            "text": seed,
            "normalized": seed,
            "method": "seed",
            "seed": seed,
            "origin": "user",
            "similarity": None,
            "provenance": {"source": "user"},
        }
        for seed in seeds
    ]
    ordered = seed_candidates + sorted(
        candidates.values(), key=lambda c: (METHOD_ORDER.index(c["method"]), seeds.index(c["seed"]))
    )
    found = len(ordered)
    ordered = ordered[: settings.discovery_max_candidates]
    _mark_existing(session, project, ordered, country, language)
    by_method: dict[str, int] = {}
    for c in ordered:
        by_method[c["method"]] = by_method.get(c["method"], 0) + 1
    unsupported = [] if english else [m for m in ("modifiers", "questions") if m in methods]
    run = SearchRun(
        organization_id=project.organization_id,
        project_id=project.id,
        kind="discovery",
        status="completed",
        algorithm=ALGORITHM,
        params={
            "seeds": seeds,
            "language": language,
            "country": country or None,
            "methods": sorted(methods),
            "category": body.category,
            "brand": body.brand,
            "website": body.website,
        },
        summary={
            "candidates": ordered,
            "found": found,
            "kept": len(ordered),
            "byMethod": by_method,
            "unsupportedMethods": unsupported,
            "invalidSeeds": invalid,
        },
        requested_by=access.principal.user.id,
        started_at=now(),
        finished_at=now(),
    )
    session.add(run)
    session.flush()
    audit(
        session,
        access,
        "discovery.run",
        project_id=project.id,
        target_type="search_run",
        target_id=run.id,
        detail={"seeds": len(seeds), "candidates": len(ordered), "methods": sorted(methods)},
    )
    session.commit()
    return out_discovery(run)


def out_discovery(run: SearchRun) -> dict:
    return {
        "runId": str(run.id),
        "at": iso(run.finished_at),
        "params": run.params,
        "found": run.summary.get("found", 0),
        "kept": run.summary.get("kept", 0),
        "byMethod": run.summary.get("byMethod", {}),
        "unsupportedMethods": run.summary.get("unsupportedMethods", []),
        "invalidSeeds": run.summary.get("invalidSeeds", []),
        "candidates": run.summary.get("candidates", []),
        "limit": get_search_settings().discovery_max_candidates,
    }


def get_discovery(session: Session, project: SearchProject, run_id: uuid.UUID) -> dict:
    """A past discovery, with each candidate's place in the project checked again now."""
    run = session.scalar(
        select(SearchRun).where(
            SearchRun.id == run_id, SearchRun.project_id == project.id, SearchRun.kind == "discovery"
        )
    )
    if run is None:
        raise not_found()
    out = out_discovery(run)
    language = run.params.get("language", project.language)
    country = run.params.get("country") or ""
    _mark_existing(session, project, out["candidates"], country, language)
    return out


def list_discoveries(session: Session, project: SearchProject, limit: int = 30) -> list[dict]:
    runs = session.scalars(
        select(SearchRun)
        .where(SearchRun.project_id == project.id, SearchRun.kind == "discovery")
        .order_by(SearchRun.created_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "runId": str(r.id),
            "at": iso(r.finished_at),
            "seeds": r.params.get("seeds", []),
            "methods": r.params.get("methods", []),
            "kept": r.summary.get("kept", 0),
            "byMethod": r.summary.get("byMethod", {}),
        }
        for r in runs
    ]
