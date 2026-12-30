"""Search intent: explainable, versioned rules.

Each rule is a word or phrase with an intent and a weight. A keyword's score for an intent is the sum
of the weights of the rules it matches; a phrase that matches takes its words, so "where to buy" is
not also counted as the question word "where". The highest score wins when it leads the next one by
at least a quarter of itself; otherwise the keyword is "ambiguous" and both intents are kept. A
keyword no rule matches is "unknown". Every result stores the matched rules, the scores and the
margin, so the classification can be read and challenged.

Rules exist for English only (version 1). Keywords in other languages are "unknown" with the reason
that no rules exist for their language yet. A person's correction always wins: it is never replaced
when keywords are classified again.
"""

import re
import uuid
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.models import SearchKeyword, SearchProject, SearchRun
from app.search import text as kt
from app.search.common import audit, iso, now

RULESET = 1
ALGORITHM = "intent-rules-en-v1"
AMBIGUOUS_BELOW = 0.25  # relative margin between the two highest scores
SUPPORTED_LANGUAGES = ("en",)
INTENT_ORDER = ("transactional", "commercial", "informational", "navigational")


@dataclass(frozen=True)
class Rule:
    id: str
    intent: str
    words: tuple[str, ...]
    weight: float


def _rules(intent: str, weighted: dict[str, float]) -> list[Rule]:
    return [
        Rule(f"{intent[:3]}:{phrase}", intent, tuple(phrase.split()), weight)
        for phrase, weight in weighted.items()
    ]


RULES_EN: list[Rule] = [
    *_rules(
        "transactional",
        {
            "buy": 1.0,
            "purchase": 1.0,
            "order": 0.6,
            "price": 0.9,
            "prices": 0.9,
            "pricing": 0.9,
            "cost": 0.7,
            "costs": 0.7,
            "cheap": 0.8,
            "cheapest": 0.8,
            "deal": 0.8,
            "deals": 0.8,
            "discount": 0.9,
            "discounts": 0.9,
            "coupon": 1.0,
            "coupons": 1.0,
            "promo": 0.9,
            "promo code": 1.0,
            "voucher": 0.9,
            "sale": 0.7,
            "for sale": 1.0,
            "shop": 0.7,
            "store": 0.5,
            "shipping": 0.8,
            "delivery": 0.6,
            "subscribe": 0.9,
            "subscription": 0.8,
            "download": 0.8,
            "booking": 0.9,
            "book": 0.5,
            "hire": 0.8,
            "rent": 0.8,
            "rental": 0.7,
            "quote": 0.6,
            "near me": 1.0,
            "free trial": 1.0,
            "trial": 0.5,
            "sign up": 0.8,
            "checkout": 1.0,
            "wholesale": 0.8,
            "in stock": 1.0,
            "online": 0.3,
            "where to buy": 1.2,
            "how much": 0.9,
        },
    ),
    *_rules(
        "commercial",
        {
            "best": 1.0,
            "top": 0.8,
            "review": 1.0,
            "reviews": 1.0,
            "rating": 0.7,
            "ratings": 0.7,
            "rated": 0.7,
            "top rated": 1.0,
            "vs": 1.0,
            "versus": 1.0,
            "compare": 1.0,
            "comparison": 1.0,
            "alternative": 1.0,
            "alternatives": 1.0,
            "alternative to": 1.0,
            "pros and cons": 1.0,
            "recommended": 0.8,
            "worth it": 1.0,
            "brands": 0.6,
            "affordable": 0.6,
            "which is better": 1.0,
            "better": 0.5,
            "ranking": 0.6,
            "buying guide": 1.0,
            "specs": 0.6,
            "features": 0.4,
        },
    ),
    *_rules(
        "informational",
        {
            "what": 0.8,
            "why": 0.9,
            "how": 0.8,
            "when": 0.7,
            "who": 0.8,
            "where": 0.6,
            "which": 0.4,
            "how to": 1.0,
            "what is": 1.0,
            "what are": 1.0,
            "how does": 0.9,
            "how do": 0.9,
            "can you": 0.7,
            "can i": 0.6,
            "does": 0.6,
            "guide": 0.8,
            "tutorial": 1.0,
            "tips": 0.9,
            "ideas": 0.8,
            "examples": 0.9,
            "example": 0.8,
            "meaning": 1.0,
            "definition": 1.0,
            "define": 1.0,
            "learn": 0.8,
            "history": 0.7,
            "benefits": 0.8,
            "facts": 0.8,
            "explained": 1.0,
            "symptoms": 0.8,
            "causes": 0.8,
            "ways to": 0.9,
            "list of": 0.8,
            "wiki": 0.7,
            "wikipedia": 0.8,
            "diy": 0.7,
            "recipe": 0.7,
            "recipes": 0.7,
            "step by step": 0.9,
            "difference between": 1.0,
        },
    ),
    *_rules(
        "navigational",
        {
            "login": 1.0,
            "log in": 1.0,
            "sign in": 1.0,
            "signin": 1.0,
            "account": 0.6,
            "my account": 1.0,
            "website": 0.7,
            "official site": 1.0,
            "official website": 1.0,
            "homepage": 0.9,
            "customer service": 0.9,
            "phone number": 0.8,
            "careers": 0.8,
            "portal": 0.8,
            "dashboard": 0.6,
        },
    ),
]
BRAND_WEIGHT = 0.8
DOMAIN_WEIGHT = 1.0
_DOMAIN = re.compile(
    r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|net|org|io|co|uk|de|fr|es|it|nl|in|au|ca|us|info|biz|app|dev|ai|shop|store)$"
)


@dataclass
class Classification:
    intent: str
    margin: float | None
    detail: dict = field(default_factory=dict)


def _phrase_at(words: list[str], phrase: tuple[str, ...], used: set[int]) -> int | None:
    n = len(phrase)
    for start in range(len(words) - n + 1):
        if tuple(words[start : start + n]) == phrase and not used & set(range(start, start + n)):
            return start
    return None


def classify(normalized: str, language: str, brand_terms: list[str] | None = None) -> Classification:
    if language not in SUPPORTED_LANGUAGES:
        return Classification(
            "unknown",
            None,
            {
                "ruleset": RULESET,
                "matched": [],
                "scores": {},
                "reason": "no_rules_for_language",
                "language": language,
            },
        )
    words = kt.tokens(normalized)
    rules = list(RULES_EN)
    for term in brand_terms or []:
        brand = tuple(kt.tokens(kt.normalize(term)))
        if brand:
            rules.append(Rule(f"nav:brand:{' '.join(brand)}", "navigational", brand, BRAND_WEIGHT))
    # Longest phrases first, so a phrase takes its words before a single-word rule can.
    rules.sort(key=lambda r: (-len(r.words), r.id))
    used: set[int] = set()
    matched = []
    scores: Counter = Counter()
    for rule in rules:
        start = _phrase_at(words, rule.words, used)
        if start is None:
            continue
        used.update(range(start, start + len(rule.words)))
        scores[rule.intent] += rule.weight
        matched.append(
            {"rule": rule.id, "intent": rule.intent, "words": " ".join(rule.words), "weight": rule.weight}
        )
    for index, word in enumerate(words):
        if index not in used and _DOMAIN.match(word):
            scores["navigational"] += DOMAIN_WEIGHT
            matched.append(
                {"rule": "nav:domain", "intent": "navigational", "words": word, "weight": DOMAIN_WEIGHT}
            )
    detail = {
        "ruleset": RULESET,
        "matched": matched,
        "scores": {k: round(v, 3) for k, v in scores.items()},
    }
    if not scores:
        detail["reason"] = "no_rule_matched"
        return Classification("unknown", None, detail)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], INTENT_ORDER.index(item[0])))
    top, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = round((top_score - second_score) / top_score, 3)
    detail["margin"] = margin
    if margin < AMBIGUOUS_BELOW:
        detail["candidates"] = [ranked[0][0], ranked[1][0]]
        detail["reason"] = "close_scores"
        return Classification("ambiguous", margin, detail)
    return Classification(top, margin, detail)


CHUNK = 2_000


def classify_ids(session: Session, project: SearchProject, ids: list[uuid.UUID], include_manual: bool) -> int:
    """Classifies the keywords by the rules. Manual corrections are skipped unless include_manual is
    set, which only clear_manual does, after a person removed their own correction."""
    classified = 0
    brand = list(project.brand_terms or [])
    for start in range(0, len(ids), CHUNK):
        query = select(SearchKeyword.id, SearchKeyword.normalized, SearchKeyword.language).where(
            SearchKeyword.project_id == project.id, SearchKeyword.id.in_(ids[start : start + CHUNK])
        )
        if not include_manual:
            query = query.where(SearchKeyword.intent_method.is_distinct_from("manual"))
        rows = session.execute(query).all()
        updates = []
        for keyword_id, normalized, language in rows:
            result = classify(normalized, language, brand)
            updates.append(
                {
                    "id": keyword_id,
                    "intent": result.intent,
                    "intent_method": "rules",
                    "intent_ruleset": RULESET,
                    "intent_detail": result.detail | {"intent": result.intent},
                    "intent_margin": result.margin,
                    "intent_note": None,
                    "intent_set_by": None,
                    "intent_set_at": None,
                }
            )
        if updates:
            session.execute(update(SearchKeyword), updates)
            classified += len(updates)
    return classified


def run(session: Session, access: OrgAccess, project: SearchProject, scope: str) -> dict:
    """Classifies the project's unclassified keywords, or all of them except manual corrections, and
    records the run with its counts."""
    started = now()
    query = select(SearchKeyword.id).where(SearchKeyword.project_id == project.id)
    if scope == "unclassified":
        query = query.where(SearchKeyword.intent.is_(None))
    else:
        query = query.where(SearchKeyword.intent_method.is_distinct_from("manual"))
    ids = list(session.scalars(query))
    classified = classify_ids(session, project, ids, include_manual=False)
    session.flush()
    summary = intent_counts(session, project)
    record = SearchRun(
        organization_id=project.organization_id,
        project_id=project.id,
        kind="intent",
        status="completed",
        algorithm=ALGORITHM,
        params={"scope": scope, "ruleset": RULESET},
        summary={"classified": classified, **summary},
        requested_by=access.principal.user.id,
        started_at=started,
        finished_at=now(),
    )
    session.add(record)
    session.flush()
    audit(
        session,
        access,
        "intent.classified",
        project_id=project.id,
        target_type="search_run",
        target_id=record.id,
        detail={"scope": scope, "classified": classified, "ruleset": RULESET},
    )
    session.commit()
    return {"runId": str(record.id), "classified": classified, **summary}


def intent_counts(session: Session, project: SearchProject) -> dict:
    rows = session.execute(
        select(SearchKeyword.intent, SearchKeyword.intent_method, func.count())
        .where(SearchKeyword.project_id == project.id)
        .group_by(SearchKeyword.intent, SearchKeyword.intent_method)
    ).all()
    by_intent: Counter = Counter()
    manual = 0
    for intent, method, count in rows:
        by_intent[intent or "unclassified"] += count
        if method == "manual":
            manual += count
    unsupported = session.scalar(
        select(func.count()).where(
            SearchKeyword.project_id == project.id, SearchKeyword.language.not_in(SUPPORTED_LANGUAGES)
        )
    )
    return {"byIntent": dict(by_intent), "manual": manual, "unsupportedLanguage": unsupported or 0}


def set_manual(
    session: Session,
    project: SearchProject,
    ids: list[uuid.UUID],
    intent: str,
    note: str | None,
    user_id: uuid.UUID,
) -> int:
    """A person's correction. The rules' own result stays in the detail, so both can be shown."""
    changed = 0
    at = now()
    for start in range(0, len(ids), CHUNK):
        result = session.execute(
            update(SearchKeyword)
            .where(SearchKeyword.project_id == project.id, SearchKeyword.id.in_(ids[start : start + CHUNK]))
            .values(
                intent=intent,
                intent_method="manual",
                intent_margin=None,
                intent_note=note,
                intent_set_by=user_id,
                intent_set_at=at,
                updated_at=at,
            )
        )
        changed += result.rowcount or 0
    return changed


def clear_manual(session: Session, project: SearchProject, ids: list[uuid.UUID]) -> int:
    manual = list(
        session.scalars(
            select(SearchKeyword.id).where(
                SearchKeyword.project_id == project.id,
                SearchKeyword.id.in_(ids),
                SearchKeyword.intent_method == "manual",
            )
        )
    )
    return classify_ids(session, project, manual, include_manual=True)


def correct(
    session: Session,
    access: OrgAccess,
    project: SearchProject,
    keyword: SearchKeyword,
    intent: str,
    note: str | None,
) -> None:
    before = keyword.intent
    set_manual(session, project, [keyword.id], intent, note, access.principal.user.id)
    audit(
        session,
        access,
        "intent.corrected",
        project_id=project.id,
        target_type="search_keyword",
        target_id=keyword.id,
        detail={"from": before, "to": intent, "note": note},
    )
    session.commit()


def reset(session: Session, access: OrgAccess, project: SearchProject, keyword: SearchKeyword) -> None:
    before = keyword.intent
    clear_manual(session, project, [keyword.id])
    session.refresh(keyword)
    audit(
        session,
        access,
        "intent.correction_removed",
        project_id=project.id,
        target_type="search_keyword",
        target_id=keyword.id,
        detail={"from": before, "to": keyword.intent},
    )
    session.commit()


def explain(keyword: SearchKeyword, set_by: str | None) -> dict:
    detail = keyword.intent_detail or {}
    return {
        "intent": keyword.intent,
        "method": keyword.intent_method,
        "ruleset": keyword.intent_ruleset,
        "margin": keyword.intent_margin,
        "rulesIntent": detail.get("intent"),
        "matched": detail.get("matched", []),
        "scores": detail.get("scores", {}),
        "candidates": detail.get("candidates"),
        "reason": detail.get("reason"),
        "note": keyword.intent_note,
        "setBy": set_by,
        "setAt": iso(keyword.intent_set_at),
        "supported": keyword.language in SUPPORTED_LANGUAGES,
    }


def overview(session: Session, project: SearchProject) -> dict:
    counts = intent_counts(session, project)
    last = session.scalar(
        select(SearchRun)
        .where(SearchRun.project_id == project.id, SearchRun.kind == "intent")
        .order_by(SearchRun.created_at.desc())
        .limit(1)
    )
    return {
        **counts,
        "ruleset": RULESET,
        "algorithm": ALGORITHM,
        "supportedLanguages": list(SUPPORTED_LANGUAGES),
        "ambiguousBelow": AMBIGUOUS_BELOW,
        "lastRun": {"id": str(last.id), "at": iso(last.finished_at), "summary": last.summary}
        if last
        else None,
        "rules": [
            {"rule": r.id, "intent": r.intent, "words": " ".join(r.words), "weight": r.weight}
            for r in RULES_EN
        ]
        + [
            {
                "rule": "nav:brand:<term>",
                "intent": "navigational",
                "words": "the project's brand names",
                "weight": BRAND_WEIGHT,
            },
            {
                "rule": "nav:domain",
                "intent": "navigational",
                "words": "a web address such as example.com",
                "weight": DOMAIN_WEIGHT,
            },
        ],
    }
