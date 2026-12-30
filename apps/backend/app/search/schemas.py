"""Request bodies of the Search Intelligence API. JSON names are camelCase, like the rest of the API.

Responses are plain dictionaries built by each service (out_* functions), so every value's source
and availability is written out where it is produced.
"""

import uuid
from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.models.search import INTENTS, OPPORTUNITY_STATUSES
from app.search.common import mistyped_year
from app.search.text import normalize, tokens

Language = Field(pattern=r"^[a-z]{2,3}$")
Country = Field(default=None, pattern=r"^[A-Z]{2}$")
# The console's proxy accepts JSON bodies of up to 64 KB, so one request names at most 1,000 keywords.
MAX_IDS = 1_000


class Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


def web_address(value: str | None) -> str | None:
    """An http(s) address as typed, without credentials or a fragment. It is never fetched here."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Enter a full address that starts with http:// or https://.")
    if parts.username or parts.password:
        raise ValueError("The address must not contain a user name or password.")
    if any(ch.isspace() for ch in value):
        raise ValueError("The address must not contain spaces.")
    return value


def _clean_terms(values: list[str]) -> list[str]:
    seen: list[str] = []
    for raw in values:
        term = " ".join(raw.split())
        if term and term.casefold() not in (s.casefold() for s in seen):
            seen.append(term)
    return seen


class ProjectIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    language: str = Language
    country: str | None = Country
    category: str | None = Field(default=None, max_length=120)
    brand_terms: list[str] = Field(default_factory=list, max_length=20)
    site_url: str | None = Field(default=None, max_length=2048)

    _site = field_validator("site_url")(web_address)

    @field_validator("name", "category")
    @classmethod
    def _trim(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        return value or None

    @field_validator("brand_terms")
    @classmethod
    def _terms(cls, values: list[str]) -> list[str]:
        if any(len(v) > 100 for v in values):
            raise ValueError("Each brand name can be at most 100 characters.")
        return _clean_terms(values)


class ProjectUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")
    country: str | None = Country
    category: str | None = Field(default=None, max_length=120)
    brand_terms: list[str] | None = Field(default=None, max_length=20)
    site_url: str | None = Field(default=None, max_length=2048)
    gsc_property_id: uuid.UUID | None = None
    # Fields named here are cleared (set to no value); others not given are left as they are.
    clear: list[Literal["country", "category", "siteUrl", "gscPropertyId"]] = Field(default_factory=list)

    _site = field_validator("site_url")(web_address)

    @field_validator("brand_terms")
    @classmethod
    def _terms(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        if any(len(v) > 100 for v in values):
            raise ValueError("Each brand name can be at most 100 characters.")
        return _clean_terms(values)


class KeywordItem(Schema):
    text: str = Field(min_length=1, max_length=400)
    method: str | None = Field(default=None, max_length=40)
    seed: str | None = Field(default=None, max_length=300)


class KeywordsIn(Schema):
    keywords: list[KeywordItem] = Field(min_length=1, max_length=MAX_IDS)
    # user: typed by a person. discovery: candidates of a discovery run, checked against the run.
    # gsc: queries Search Console measured for the project's linked property, checked against its rows.
    origin: Literal["user", "discovery", "gsc"] = "user"
    run_id: uuid.UUID | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")
    country: str | None = Country
    list_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _run(self) -> "KeywordsIn":
        if self.origin == "discovery" and self.run_id is None:
            raise ValueError("Discovery candidates need the runId of their discovery run.")
        return self


KEYWORD_SORTS = ("text", "newest", "oldest", "words")


class KeywordFilter(Schema):
    """The keyword explorer's filters, also used to choose keywords for a bulk action or export."""

    q: str | None = Field(default=None, max_length=300)
    intent: str | None = Field(
        default=None,
        pattern=r"^(informational|navigational|commercial|transactional|"
        r"unknown|ambiguous|unclassified)$",
    )
    intent_method: Literal["rules", "manual"] | None = None
    origin: Literal["user", "generated", "import", "gsc"] | None = None
    list_id: uuid.UUID | None = None
    cluster_id: uuid.UUID | None = None
    topic_id: uuid.UUID | None = None
    mapped: bool | None = None
    clustered: bool | None = None
    has_metrics: bool | None = None
    country: str | None = Field(default=None, pattern=r"^([A-Z]{2}|none)$")
    min_words: int | None = Field(default=None, ge=1, le=50)
    max_words: int | None = Field(default=None, ge=1, le=50)
    # A segment (app.search.segments): brand, non_brand or a named segment's id.
    segment: str | None = Field(default=None, pattern=r"^(brand|non_brand|s[0-9a-f]{12})$")


# Segments (app.search.segments). The limits are repeated there for the API's answers.
SEGMENT_RESERVED = frozenset({"brand", "non-brand", "non brand", "nonbrand"})


def _segment_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    if not value:
        raise ValueError("Give the segment a name.")
    if len(value) > 60:
        raise ValueError("A segment's name can be at most 60 characters.")
    if value.casefold() in SEGMENT_RESERVED:
        raise ValueError(
            "Brand and Non-brand come from the project's brand names, so a segment of your own needs "
            "another name."
        )
    return value


def _segment_terms(values: list[str] | None) -> list[str] | None:
    """Terms with blank entries dropped, each once by its words. A term without a word is refused."""
    if values is None:
        return None
    kept: list[str] = []
    words: list[str] = []
    for raw in values:
        term = " ".join(raw.split())
        if not term:
            continue
        if len(term) > 100:
            raise ValueError("Each term can be at most 100 characters.")
        w = " ".join(tokens(normalize(term)))
        if not w:
            raise ValueError(f"“{term}” has no word to match.")
        if w not in words:
            kept.append(term)
            words.append(w)
    return kept


def apart(terms: list[str] | None, exclude: list[str] | None) -> None:
    """Refuses a word that is both in a segment's terms and in its exclusions."""
    if not terms or not exclude:
        return
    words = {" ".join(tokens(normalize(t))) for t in terms}
    both = next((t for t in exclude if " ".join(tokens(normalize(t))) in words), None)
    if both is not None:
        raise ValueError(
            f"“{both}” is in both lists, the words to contain and the words to leave out. Keep it in one."
        )


class SegmentIn(Schema):
    name: str = Field(max_length=200)
    terms: list[str] = Field(max_length=50)
    exclude: list[str] = Field(default_factory=list, max_length=50)

    _name = field_validator("name")(_segment_name)
    _terms = field_validator("terms", "exclude")(_segment_terms)

    @model_validator(mode="after")
    def _valid(self) -> "SegmentIn":
        if not self.terms:
            raise ValueError("Give at least one term.")
        apart(self.terms, self.exclude)
        return self


class SegmentUpdate(Schema):
    name: str | None = Field(default=None, max_length=200)
    terms: list[str] | None = Field(default=None, max_length=50)
    exclude: list[str] | None = Field(default=None, max_length=50)

    _name = field_validator("name")(_segment_name)
    _terms = field_validator("terms", "exclude")(_segment_terms)

    @model_validator(mode="after")
    def _valid(self) -> "SegmentUpdate":
        if self.terms is not None and not self.terms:
            raise ValueError("Give at least one term.")
        apart(self.terms, self.exclude)
        return self


BULK_ACTIONS = (
    "delete",
    "add_to_list",
    "remove_from_list",
    "set_intent",
    "clear_manual_intent",
    "classify_intent",
)


class BulkIn(Schema):
    action: Literal[
        "delete", "add_to_list", "remove_from_list", "set_intent", "clear_manual_intent", "classify_intent"
    ]
    keyword_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=MAX_IDS)
    # Instead of ids: every keyword the explorer's filter matches.
    filter: KeywordFilter | None = None
    list_id: uuid.UUID | None = None
    intent: Literal[INTENTS] | None = None  # type: ignore[valid-type]
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _selection(self) -> "BulkIn":
        if (self.keyword_ids is None) == (self.filter is None):
            raise ValueError("Choose keywords by keywordIds or by filter, not both.")
        if self.action in ("add_to_list", "remove_from_list") and self.list_id is None:
            raise ValueError("This action needs a listId.")
        if self.action == "set_intent" and self.intent is None:
            raise ValueError("This action needs an intent.")
        return self


class ListIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def _trim(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter a name.")
        return value


class ListUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def _trim(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter a name.")
        return value


class ConfirmName(Schema):
    # The project's or list's name, typed again: it is deleted only when the name matches.
    confirm_name: str = Field(min_length=1, max_length=120)


DISCOVERY_METHODS = ("modifiers", "questions", "word_order", "context", "related")


class DiscoverIn(Schema):
    seeds: list[str] = Field(min_length=1, max_length=50)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")
    country: str | None = Country
    category: str | None = Field(default=None, max_length=120)
    brand: str | None = Field(default=None, max_length=100)
    website: str | None = Field(default=None, max_length=2048)
    methods: list[Literal["modifiers", "questions", "word_order", "context", "related"]] = Field(
        default_factory=lambda: list(DISCOVERY_METHODS), min_length=1
    )

    _site = field_validator("website")(web_address)

    @field_validator("seeds")
    @classmethod
    def _seeds(cls, values: list[str]) -> list[str]:
        cleaned = _clean_terms(values)
        if not cleaned:
            raise ValueError("Enter at least one seed keyword.")
        if any(len(v) > 300 for v in cleaned):
            raise ValueError("Each seed can be at most 300 characters.")
        return cleaned


class IntentIn(Schema):
    intent: Literal[INTENTS]  # type: ignore[valid-type]
    note: str | None = Field(default=None, max_length=300)


class ClassifyIn(Schema):
    # unclassified: keywords not classified yet. all: every keyword except a person's corrections.
    scope: Literal["unclassified", "all"] = "unclassified"


class ClusterRunIn(Schema):
    threshold: float | None = Field(default=None, ge=0.2, le=0.9)


class ClusterUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    topic_id: uuid.UUID | None = None
    clear_topic: bool = False
    locked: bool | None = None


class ClusterMembersIn(Schema):
    add: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_IDS)
    remove: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_IDS)


class ClusterCreate(Schema):
    name: str = Field(min_length=1, max_length=300)
    keyword_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_IDS)
    topic_id: uuid.UUID | None = None


class ClusterMerge(Schema):
    into_cluster_id: uuid.UUID


class TopicIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None


class TopicUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None
    clear_parent: bool = False
    locked: bool | None = None
    archived: bool | None = None


class TopicClustersIn(Schema):
    cluster_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class MappingIn(Schema):
    url: str = Field(min_length=1, max_length=2048)
    keyword_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    role: Literal["primary", "secondary"] = "secondary"
    note: str | None = Field(default=None, max_length=300)

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        checked = web_address(value)
        if checked is None:
            raise ValueError("Enter the page address.")
        return checked

    @model_validator(mode="after")
    def _one_primary(self) -> "MappingIn":
        if self.role == "primary" and len(self.keyword_ids) != 1:
            raise ValueError("A page has one primary keyword: choose one keyword for the primary role.")
        return self


class MappingUpdate(Schema):
    role: Literal["primary", "secondary"] | None = None
    note: str | None = Field(default=None, max_length=300)


class OpportunityStatusIn(Schema):
    status: Literal[OPPORTUNITY_STATUSES]  # type: ignore[valid-type]
    reason: str | None = Field(default=None, max_length=300)


IMPORT_FIELDS = (
    "keyword",
    "search_volume",
    "keyword_difficulty",
    "cpc",
    "competition",
    "intent",
    "country",
    "language",
    "source",
    "date",
    "clicks",
    "impressions",
    "ctr",
    "position",
    "page",
)


class ImportCommit(Schema):
    # Field name -> column number (0-based) in the file. "keyword" is required.
    column_mapping: dict[str, int]
    declared_source: str | None = Field(default=None, max_length=120)
    period_start: date | None = None
    period_end: date | None = None
    default_country: str | None = Country
    default_language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")
    list_id: uuid.UUID | None = None

    @field_validator("column_mapping")
    @classmethod
    def _mapping(cls, value: dict[str, int]) -> dict[str, int]:
        unknown = sorted(set(value) - set(IMPORT_FIELDS))
        if unknown:
            raise ValueError(f"Unknown fields: {', '.join(unknown)}.")
        if "keyword" not in value:
            raise ValueError("Choose the column that holds the keywords.")
        columns = list(value.values())
        if any(c < 0 for c in columns):
            raise ValueError("Column numbers start at 0.")
        if len(set(columns)) != len(columns):
            raise ValueError("Each column can be used for one field only.")
        return value

    @model_validator(mode="after")
    def _period(self) -> "ImportCommit":
        if (self.period_start is None) != (self.period_end is None):
            raise ValueError("Give both the first and the last day of the period, or neither.")
        if self.period_start and self.period_end and self.period_start > self.period_end:
            raise ValueError("The period's first day must not be after its last day.")
        if self.period_start and (problem := mistyped_year(self.period_start)):
            raise ValueError(f"The period starts {problem}.")
        return self


class GscConnectIn(Schema):
    return_to: str = Field(default="/search/settings", max_length=300)

    @field_validator("return_to")
    @classmethod
    def _path(cls, value: str) -> str:
        # Only a path of the Search workspace: never another site.
        if (
            not value.startswith("/search")
            or "//" in value
            or "\\" in value
            or any(c.isspace() for c in value)
        ):
            raise ValueError("Return to a page of the Search workspace.")
        return value


class GscCallbackIn(Schema):
    state: str = Field(min_length=16, max_length=200)
    code: str | None = Field(default=None, max_length=2000)
    error: str | None = Field(default=None, max_length=200)


class GscSyncIn(Schema):
    days: int | None = Field(default=None, ge=1, le=480)


class GscSelectIn(Schema):
    selected: bool


class GscAutoSyncIn(Schema):
    enabled: bool


class GscDeleteIn(Schema):
    # Deleting synced Search Console data asks for the word "delete", typed.
    confirm: Literal["delete"]
