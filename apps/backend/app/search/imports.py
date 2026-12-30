"""Customer keyword files: upload, preview, column mapping, validation and import.

1. Stage: the uploaded file is read and checked (app.search.files) and kept for a day with its header,
   its first rows and a suggested column mapping.
2. Validate: with a column mapping, every row is checked. Nothing is written; the answer counts valid,
   invalid and duplicate rows and the keywords already in the project, with the first invalid rows
   and their reasons.
3. Commit: the same checks, then keywords are added, every metric value is kept as its own row with the
   file, row and stated source, and performance figures are stored apart from Search Console's. A file
   of up to import_inline_max_rows rows is imported in the request; a larger one is queued for the
   worker (app.search.jobs), which imports it in one transaction while the import shows "importing".
   If it cannot be completed, it goes back to waiting with the reason.

Values are kept as the file states them and labelled as imported: ZoiQuest does not verify them. A
cell that cannot be read as the field's kind of value makes the row invalid; it is never guessed or
replaced by zero.
"""

import hashlib
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import (
    SearchImport,
    SearchKeywordList,
    SearchMetricObservation,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
)
from app.search import keywords as kw
from app.search.common import audit, copy_rows, iso, mistyped_year, not_found, now
from app.search.files import (
    STAGED_MAGIC,
    ErrorValue,
    FileRefused,
    Formula,
    Table,
    TooLong,
    pack_table,
    read_table,
    unpack_table,
    write_csv,
    write_xlsx,
)
from app.search.schemas import IMPORT_FIELDS, ImportCommit, web_address
from app.search.settings import get_search_settings
from app.search.text import url_hash

SAMPLE_ROWS = 20
METRIC_FIELDS = {
    "search_volume": "search_volume",
    "keyword_difficulty": "keyword_difficulty",
    "cpc": "cpc",
    "competition": "competition",
    "intent": "intent_label",
}
PERFORMANCE_FIELDS = ("clicks", "impressions", "ctr", "position")

# Header names that suggest a field, compared without case, spaces or punctuation.
SYNONYMS = {
    "keyword": (
        "keyword",
        "keywords",
        "query",
        "queries",
        "topqueries",
        "searchterm",
        "searchquery",
        "term",
        "keyphrase",
        "phrase",
    ),
    "search_volume": (
        "volume",
        "searchvolume",
        "avgmonthlysearches",
        "monthlysearches",
        "sv",
        "searches",
        "globalvolume",
    ),
    "keyword_difficulty": ("kd", "keyworddifficulty", "difficulty", "kdpercent", "seodifficulty"),
    "cpc": ("cpc", "costperclick", "avgcpc", "cpcusd", "cpceur", "cpcgbp", "cpcinr"),
    "competition": (
        "competition",
        "competitionindexedvalue",
        "comp",
        "competitivedensity",
        "competitionindex",
    ),
    "intent": ("intent", "searchintent", "intents"),
    "country": ("country", "location", "market", "database", "countrycode"),
    "language": ("language", "lang", "languagecode"),
    "source": ("source", "datasource"),
    "date": ("date", "day", "observedon", "observed"),
    "clicks": ("clicks",),
    "impressions": ("impressions",),
    "ctr": ("ctr", "clickthroughrate"),
    "position": ("position", "averageposition", "avgposition", "rank", "ranking"),
    "page": ("page", "url", "landingpage", "toppages", "address", "pageurl"),
}

TEMPLATE_HEADER = [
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
]


# A template with the columns of one kind of file. Any file may still mix them (TEMPLATE_HEADER).
TEMPLATES = {
    "keywords": ["keyword", *METRIC_FIELDS, "country", "language", "source", "date"],
    "performance": ["keyword", "date", "page", *PERFORMANCE_FIELDS],
}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("%", "percent"))


def suggest_mapping(header: list[str]) -> dict[str, int]:
    suggested: dict[str, int] = {}
    for index, name in enumerate(header):
        key = _key(name)
        for field_name, names in SYNONYMS.items():
            if field_name not in suggested and key in names:
                suggested[field_name] = index
                break
    return suggested


def _plain(value):
    """A cell as JSON for the preview: formulas and errors are shown as such, never calculated."""
    if isinstance(value, Formula):
        return {"formula": value.text}
    if isinstance(value, ErrorValue):
        return {"error": value.text}
    if isinstance(value, TooLong):
        return {"tooLong": value.length}
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def out_import(row: SearchImport) -> dict:
    return {
        "id": str(row.id),
        "fileName": row.file_name,
        "fileFormat": row.file_format,
        "byteSize": row.byte_size,
        "sha256": row.file_sha256,
        "encoding": row.encoding,
        "delimiter": row.delimiter,
        "sheetName": row.sheet_name,
        "status": row.status,
        "rowCount": row.row_count,
        "header": row.header,
        "suggestedMapping": row.suggested_mapping,
        "columnMapping": row.column_mapping,
        "declaredSource": row.declared_source,
        "periodStart": iso(row.period_start),
        "periodEnd": iso(row.period_end),
        "result": row.result,
        "error": row.error,
        "createdAt": iso(row.created_at),
        "expiresAt": iso(row.expires_at),
        "committedAt": iso(row.committed_at),
    }


def _same_file(session: Session, row: SearchImport) -> list[dict]:
    """The project's committed imports of a file with exactly the same contents, the latest first, so
    that the same file is not imported twice by accident."""
    found = session.execute(
        select(SearchImport.id, SearchImport.file_name, SearchImport.committed_at)
        .where(
            SearchImport.project_id == row.project_id,
            SearchImport.file_sha256 == row.file_sha256,
            SearchImport.status == "committed",
            SearchImport.id != row.id,
        )
        .order_by(SearchImport.committed_at.desc())
    )
    return [{"id": str(i), "fileName": name, "committedAt": iso(at)} for i, name, at in found]


def expire_staged(session: Session) -> int:
    """Staged files past their day are dropped; the import's record stays, marked expired."""
    result = session.execute(
        update(SearchImport)
        .where(SearchImport.status == "staged", SearchImport.expires_at < now())
        .values(status="expired", staged_file=None)
    )
    return result.rowcount or 0


def stage(session: Session, access: OrgAccess, project: SearchProject, file_name: str, data: bytes) -> dict:
    settings = get_search_settings()
    name = re.sub(r"[\x00-\x1f\\/]", "_", file_name).strip()[:200] or "upload"
    digest = hashlib.sha256(data).hexdigest()
    try:
        table = read_table(name, data, settings)
    except FileRefused as refused:
        failed = SearchImport(
            organization_id=project.organization_id,
            project_id=project.id,
            uploaded_by=access.principal.user.id,
            file_name=name,
            file_sha256=digest,
            byte_size=len(data),
            file_format="xlsx" if data.startswith(b"PK") else "csv",
            status="failed",
            error=str(refused)[:500],
        )
        session.add(failed)
        session.flush()
        audit(
            session,
            access,
            "import.refused",
            project_id=project.id,
            target_type="search_import",
            target_id=failed.id,
            detail={"fileName": name, "bytes": len(data), "reason": str(refused)[:200]},
            outcome="refused",
        )
        session.commit()
        raise ApiError(422, "file_refused", str(refused)) from None
    row = SearchImport(
        organization_id=project.organization_id,
        project_id=project.id,
        uploaded_by=access.principal.user.id,
        file_name=name,
        file_sha256=digest,
        byte_size=len(data),
        file_format=table.file_format,
        encoding=table.encoding,
        delimiter=table.delimiter,
        sheet_name=table.sheet_name,
        status="staged",
        staged_file=pack_table(table),
        header=table.header,
        sample=[[_plain(c) for c in r] for r in table.rows[:SAMPLE_ROWS]],
        row_count=len(table.rows),
        suggested_mapping=suggest_mapping(table.header),
        result={"warnings": table.warnings},
        expires_at=now() + timedelta(hours=settings.import_staged_hours),
    )
    session.add(row)
    session.flush()
    audit(
        session,
        access,
        "import.staged",
        project_id=project.id,
        target_type="search_import",
        target_id=row.id,
        detail={"fileName": name, "bytes": len(data), "rows": len(table.rows), "format": table.file_format},
    )
    session.commit()
    return out_import(row) | {
        "sample": row.sample,
        "warnings": table.warnings,
        "sameFile": _same_file(session, row),
    }


def get_import(session: Session, project: SearchProject, import_id: uuid.UUID) -> SearchImport:
    row = session.scalar(
        select(SearchImport).where(SearchImport.id == import_id, SearchImport.project_id == project.id)
    )
    if row is None:
        raise not_found()
    return row


def import_detail(session: Session, project: SearchProject, row: SearchImport) -> dict:
    detail = out_import(row) | {
        "sample": row.sample,
        "warnings": (row.result or {}).get("warnings", []),
        "invalidRows": row.invalid_rows,
        "sameFile": _same_file(session, row),
    }
    if row.status == "importing":
        # A project has at most one import waiting for the worker or running (a unique index).
        run = session.scalar(
            select(SearchRun).where(
                SearchRun.project_id == project.id,
                SearchRun.kind == "import",
                SearchRun.status.in_(("queued", "running")),
            )
        )
        detail["run"] = (
            {
                "status": run.status,
                "attempts": run.attempts,
                "queuedAt": iso(run.created_at),
                "startedAt": iso(run.started_at),
                "note": run.error,
            }
            if run is not None
            else None
        )
    return detail


def list_imports(session: Session, project: SearchProject) -> list[dict]:
    expire_staged(session)
    session.commit()
    rows = session.scalars(
        select(SearchImport)
        .where(SearchImport.project_id == project.id)
        .order_by(SearchImport.created_at.desc())
        .limit(200)
    ).all()
    return [out_import(r) for r in rows]


def cancel(session: Session, access: OrgAccess, project: SearchProject, row: SearchImport) -> dict:
    if row.status == "importing":
        raise ApiError(409, "importing", "The file is being imported; it can no longer be cancelled.")
    if row.status != "staged":
        raise ApiError(409, "not_staged", "Only a file waiting to be imported can be cancelled.")
    row.status = "cancelled"
    row.staged_file = None
    audit(
        session,
        access,
        "import.cancelled",
        project_id=project.id,
        target_type="search_import",
        target_id=row.id,
        detail={"fileName": row.file_name},
    )
    session.commit()
    return out_import(row)


# Reading values ---------------------------------------------------------------------------------

_CURRENCIES = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY", "A$": "AUD", "C$": "CAD"}
_SYMBOLS = sorted(_CURRENCIES, key=len, reverse=True)  # "A$" before "$"
_CODES = (
    "USD",
    "EUR",
    "GBP",
    "INR",
    "JPY",
    "AUD",
    "CAD",
    "CHF",
    "SEK",
    "NOK",
    "DKK",
    "PLN",
    "BRL",
    "MXN",
    "ZAR",
)


class Invalid(Exception):
    pass


_THOUSANDS = re.compile(r"-?\d{1,3}(,\d{3})+(\.\d+)?")
_DECIMAL_COMMA = re.compile(r"-?\d+,\d{1,2}")
_DOTTED_THOUSANDS = re.compile(r"-?[1-9]\d{0,2}(\.\d{3})+")
_RANGE = re.compile(r"\s*([\d.,]+\s*[kKmM]?)\s*[-–]\s*([\d.,]+\s*[kKmM]?)\s*")
_OPEN_ENDED = re.compile(r"[\d.,]+\s*[kKmM]?\s*\+")


def _text(value) -> str:
    if isinstance(value, Formula):
        raise Invalid("is a formula; formulas are not imported")
    if isinstance(value, ErrorValue):
        raise Invalid(f"is a spreadsheet error ({value.text})")
    if isinstance(value, TooLong):
        raise Invalid(f"is too long ({value.length} characters)")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _number(value, *, allow_suffix: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise Invalid("is not a number")
    if isinstance(value, int | float):
        return Decimal(str(value))
    text = _text(value).replace("\u00a0", " ").replace(" ", "")
    multiplier = Decimal(1)
    if allow_suffix and text[-1:].lower() in ("k", "m"):
        multiplier = Decimal(1000) if text[-1].lower() == "k" else Decimal(1_000_000)
        text = text[:-1]
    if "," not in text and "." not in text:
        pass  # a plain number: the usual case
    elif _THOUSANDS.fullmatch(text):
        text = text.replace(",", "")
    elif _DECIMAL_COMMA.fullmatch(text):
        text = text.replace(",", ".")  # a decimal comma: 1,25
    elif _DOTTED_THOUSANDS.fullmatch(text) and not allow_suffix:  # "1.200", not "0.045"
        raise Invalid(f'"{text}" is ambiguous: write it without a thousands separator')
    try:
        number = Decimal(text) * multiplier
    except InvalidOperation:
        raise Invalid("is not a number") from None
    if not number.is_finite():
        raise Invalid("is not a number")
    return number


def parse_volume(value) -> tuple[Decimal | None, Decimal | None, str | None]:
    text = _text(value) if not isinstance(value, int | float) else None
    if text is not None:
        match = _RANGE.fullmatch(text)
        if match:
            low, high = _number(match.group(1), allow_suffix=True), _number(match.group(2), allow_suffix=True)
            if low < 0 or high < low:
                raise Invalid("is not a valid range")
            return low, high, text[:60]
        if _OPEN_ENDED.fullmatch(text):
            return None, None, text[:60]  # "10K+" has no upper end: kept as stated, not as a number
    number = _number(value, allow_suffix=True)
    if number < 0:
        raise Invalid("must not be negative")
    if number != number.to_integral_value():
        raise Invalid("must be a whole number of searches")
    return number, number, None


def parse_difficulty(value) -> Decimal:
    number = _number(value)
    if not 0 <= number <= 100:
        raise Invalid("must be between 0 and 100")
    return number


def parse_cpc(value) -> tuple[Decimal, str | None]:
    unit = None
    if isinstance(value, int | float):
        number = Decimal(str(value))
    else:
        text = _text(value)
        for symbol in _SYMBOLS:
            if symbol in text:
                unit = _CURRENCIES[symbol]
                text = text.replace(symbol, "")
                break
        upper = text.upper()
        for code in _CODES:
            if code in upper:
                unit = code
                text = re.sub(code, "", text, flags=re.IGNORECASE)
                break
        number = _number(text)
    if number < 0:
        raise Invalid("must not be negative")
    return number, unit


def parse_competition(value) -> tuple[Decimal | None, str | None, str | None]:
    if isinstance(value, str) and value.strip().lower() in ("low", "medium", "high", "unknown"):
        return None, value.strip().capitalize(), "level"
    number = _number(value)
    if 0 <= number <= 1:
        return number, None, "0-1"
    if 1 < number <= 100:
        return number, None, "0-100"
    raise Invalid("must be Low, Medium, High, a value from 0 to 1, or an index from 0 to 100")


def parse_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
    if not match:
        raise Invalid("must be a date written as YYYY-MM-DD")
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise Invalid("is not a real date") from None


def parse_count(value) -> int:
    number = _number(value)
    if number < 0 or number != number.to_integral_value():
        raise Invalid("must be a whole number, 0 or more")
    if number > 2_000_000_000:
        raise Invalid("is too large")
    return int(number)


def parse_ctr(value) -> float:
    if isinstance(value, str) and value.strip().endswith("%"):
        number = _number(value.strip()[:-1]) / 100
    else:
        number = _number(value)
        if number > 1:
            raise Invalid("must be a percentage such as 3.5% or a fraction such as 0.035")
    if not 0 <= number <= 1:
        raise Invalid("must be between 0% and 100%")
    return float(number)


def parse_position(value) -> float:
    number = _number(value)
    if number < 1:
        raise Invalid("must be 1 or more")
    return float(number)


# Validation -------------------------------------------------------------------------------------


@dataclass
class Checked:
    rows: int = 0
    valid: list[dict] = field(default_factory=list)
    invalid: list[dict] = field(default_factory=list)
    invalid_count: int = 0
    duplicate_count: int = 0
    metric_counts: Counter = field(default_factory=Counter)
    performance_rows: int = 0
    performance_page_rows: int = 0  # of them, the rows naming a page
    warnings: list[str] = field(default_factory=list)


def check_mapping(header: list[str], body: ImportCommit) -> None:
    """The checks that need only the file's header: made before a file is queued, too."""
    mapping = body.column_mapping
    if any(column >= len(header) for column in mapping.values()):
        raise ApiError(422, "invalid_mapping", "A chosen column is not in the file.")
    if any(f in mapping for f in PERFORMANCE_FIELDS) and "date" not in mapping and body.period_start is None:
        raise ApiError(
            422,
            "period_required",
            "Clicks, impressions, CTR or position need a date column or the period the file covers.",
        )


def check_rows(project: SearchProject, table: Table, body: ImportCommit) -> Checked:
    settings = get_search_settings()
    check_mapping(table.header, body)
    mapping = body.column_mapping
    default_language = body.default_language or project.language
    default_country = body.default_country if body.default_country is not None else (project.country or "")
    checked = Checked(rows=len(table.rows), warnings=list(table.warnings))
    first_row_of: dict[tuple, int] = {}

    def refuse(number: int, field_name: str | None, reason: str) -> None:
        checked.invalid_count += 1
        if len(checked.invalid) < settings.import_invalid_rows_kept:
            checked.invalid.append({"row": number, "field": field_name, "reason": reason})

    for number, cells in zip(table.row_numbers, table.rows, strict=True):

        def cell(name: str, row: list = cells):
            return row[mapping[name]] if name in mapping else None

        current = "keyword"
        try:
            raw_keyword = cell("keyword")
            if raw_keyword is None:
                raise Invalid("is empty")
            language = default_language
            if cell("language") is not None:
                current = "language"
                language = _text(cell("language")).lower()
                if not re.fullmatch(r"[a-z]{2,3}", language):
                    raise Invalid("must be a two- or three-letter language code such as en")
            current = "keyword"
            prepared = kw.prepare(_text(raw_keyword), language)
            if isinstance(prepared, str):
                raise Invalid(
                    prepared[:-1].replace("The keyword ", "")
                    if prepared.startswith("The keyword")
                    else prepared
                )
            country = default_country
            if cell("country") is not None:
                current = "country"
                country = _text(cell("country")).upper()
                if not re.fullmatch(r"[A-Z]{2}", country):
                    raise Invalid("must be a two-letter country code such as US")
            observed = None
            if cell("date") is not None:
                current = "date"
                observed = parse_date(cell("date"))
                if problem := mistyped_year(observed):
                    raise Invalid(f"is {problem}")
            page = None
            if cell("page") is not None:
                current = "page"
                try:
                    page = web_address(_text(cell("page")))
                except ValueError as error:
                    raise Invalid(str(error)) from None
            source_label = body.declared_source
            if cell("source") is not None:
                current = "source"
                source_label = _text(cell("source"))[:120] or source_label
            metrics: dict[str, dict] = {}
            for field_name, metric in METRIC_FIELDS.items():
                value = cell(field_name)
                if value is None:
                    continue
                current = field_name
                if field_name == "search_volume":
                    low, high, text = parse_volume(value)
                    metrics[metric] = {
                        "value_low": low,
                        "value_high": high,
                        "value_text": text,
                        "unit": "searches/month",
                    }
                elif field_name == "keyword_difficulty":
                    amount = parse_difficulty(value)
                    metrics[metric] = {"value_low": amount, "value_high": amount, "unit": "0-100"}
                elif field_name == "cpc":
                    amount, unit = parse_cpc(value)
                    metrics[metric] = {"value_low": amount, "value_high": amount, "unit": unit}
                elif field_name == "competition":
                    amount, text, unit = parse_competition(value)
                    metrics[metric] = {
                        "value_low": amount,
                        "value_high": amount,
                        "value_text": text,
                        "unit": unit,
                    }
                elif field_name == "intent":
                    metrics[metric] = {"value_text": _text(value)[:60]}
            performance: dict = {}
            for field_name in PERFORMANCE_FIELDS:
                value = cell(field_name)
                if value is None:
                    continue
                current = field_name
                if field_name in ("clicks", "impressions"):
                    performance[field_name] = parse_count(value)
                elif field_name == "ctr":
                    performance["ctr_reported"] = parse_ctr(value)
                else:
                    performance["position"] = parse_position(value)
        except Invalid as problem:
            refuse(number, current, f"{current.replace('_', ' ').capitalize()} {problem}.")
            continue
        duplicate_key = (prepared.normalized, country, language, observed, page)
        if duplicate_key in first_row_of:
            checked.duplicate_count += 1
            refuse(
                number,
                "keyword",
                f"Duplicate of row {first_row_of[duplicate_key]}: the same keyword, market, date and page.",
            )
            continue
        first_row_of[duplicate_key] = number
        for metric in metrics:
            checked.metric_counts[metric] += 1
        if performance:
            checked.performance_rows += 1
            if page:
                checked.performance_page_rows += 1
        checked.valid.append(
            {
                "number": number,
                "prepared": prepared,
                "country": country,
                "language": language,
                "observed": observed,
                "page": page,
                "source_label": source_label,
                "metrics": metrics,
                "performance": performance,
            }
        )
    return checked


def _waiting(row: SearchImport) -> None:
    """Refuses a file that is not waiting to be imported. (A waiting file always has its table: the
    database checks it.)"""
    if row.status == "importing":
        raise ApiError(409, "importing", "This file is already being imported.")
    if row.status != "staged":
        raise ApiError(409, "not_staged", "This file is no longer waiting to be imported. Upload it again.")
    if row.expires_at is not None and row.expires_at < now():
        raise ApiError(409, "expired", "This upload expired. Upload the file again.")


def _table(row: SearchImport) -> Table:
    data = bytes(row.staged_file or b"")
    if not data.startswith(STAGED_MAGIC):
        raise ApiError(409, "not_staged", "This upload can no longer be read. Upload the file again.")
    return unpack_table(data)


def _summary(checked: Checked, existing: int, unique_keywords: int) -> dict:
    return {
        "rows": checked.rows,
        "validRows": len(checked.valid),
        "invalidRows": checked.invalid_count,
        "duplicateRows": checked.duplicate_count,
        "keywordsInFile": unique_keywords,
        "existingKeywords": existing,
        "newKeywords": unique_keywords - existing,
        "metricValues": dict(checked.metric_counts),
        "performanceRows": checked.performance_rows,
        "performancePageRows": checked.performance_page_rows,
        "warnings": checked.warnings,
    }


def _keys(checked: Checked) -> list[tuple[str, str, str]]:
    return list({(v["prepared"].normalized, v["country"], v["language"]) for v in checked.valid})


def validate(session: Session, project: SearchProject, row: SearchImport, body: ImportCommit) -> dict:
    _waiting(row)
    checked = check_rows(project, _table(row), body)
    keys = _keys(checked)
    existing = len(kw.find_keys(session, project.id, keys))
    return _summary(checked, existing, len(keys)) | {"invalid": checked.invalid[:200]}


def commit(
    session: Session, access: OrgAccess, project: SearchProject, row: SearchImport, body: ImportCommit
) -> dict:
    """Imports a waiting file in the request, or queues it for the worker when it has more than
    import_inline_max_rows rows: the console's server waits at most 30 s for an answer."""
    session.refresh(row, with_for_update=True)  # one commit at a time for a file
    _waiting(row)
    check_mapping(row.header or [], body)
    keyword_list = kw.get_list(session, project, body.list_id) if body.list_id else None
    if (row.row_count or 0) > get_search_settings().import_inline_max_rows:
        return _queue(session, access, project, row, body)
    return _apply(session, project, row, body, keyword_list, access.principal.user.id)


def _queue(
    session: Session, access: OrgAccess, project: SearchProject, row: SearchImport, body: ImportCommit
) -> dict:
    row.status = "importing"
    row.error = None
    # Kept with the file, so a file that goes back to waiting is offered with the same choices.
    row.column_mapping = body.column_mapping
    row.declared_source = body.declared_source
    row.period_start = body.period_start
    row.period_end = body.period_end
    run = SearchRun(
        organization_id=project.organization_id,
        project_id=project.id,
        kind="import",
        status="queued",
        params={"importId": str(row.id), "commit": body.model_dump(mode="json", by_alias=True)},
        requested_by=access.principal.user.id,
    )
    session.add(run)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise ApiError(
            409,
            "already_importing",
            "Another file is being imported into this project. Import this one when it has finished.",
        ) from None
    audit(
        session,
        access,
        "import.queued",
        project_id=project.id,
        target_type="search_import",
        target_id=row.id,
        detail={"fileName": row.file_name, "rows": row.row_count, "runId": str(run.id)},
    )
    session.commit()
    return import_detail(session, project, row)


# Each value is its own row: the column order of the COPY below.
OBSERVATION_COLUMNS = (
    "organization_id",
    "project_id",
    "keyword_id",
    "import_id",
    "metric",
    "value_low",
    "value_high",
    "value_text",
    "unit",
    "source_label",
    "source_row",
    "observed_on",
    "collected_at",
)
PERFORMANCE_COLUMNS = (
    "organization_id",
    "source_kind",
    "import_id",
    "project_id",
    "grouping",
    "period_start",
    "period_end",
    "query",
    "query_normalized",
    "page",
    "page_hash",
    "clicks",
    "impressions",
    "position",
    "ctr_reported",
)


def _apply(
    session: Session,
    project: SearchProject,
    row: SearchImport,
    body: ImportCommit,
    keyword_list: SearchKeywordList | None,
    user_id: uuid.UUID | None,
    run: SearchRun | None = None,
) -> dict:
    """Imports a waiting file: its keywords, then every metric value and performance figure with its
    row and stated source. One transaction, which also completes the worker's run when there is one."""
    started = time.perf_counter()
    checked = check_rows(project, _table(row), body)
    if not checked.valid:
        raise ApiError(422, "nothing_valid", "No row of the file is valid with this column mapping.")
    items = [
        kw.NewKeyword(
            v["prepared"],
            v["country"],
            v["language"],
            "import",
            {"via": "import", "importId": str(row.id), "fileName": row.file_name, "row": v["number"]},
        )
        for v in checked.valid
    ]
    inserted = kw.insert_keywords(session, project, items, user_id)
    collected = now()
    observations: list[tuple] = []
    performance: list[tuple] = []
    for v in checked.valid:
        keyword_id = inserted.ids[(v["prepared"].normalized, v["country"], v["language"])]
        for metric, values in v["metrics"].items():
            observations.append(
                (
                    project.organization_id,
                    project.id,
                    keyword_id,
                    row.id,
                    metric,
                    values.get("value_low"),
                    values.get("value_high"),
                    values.get("value_text"),
                    values.get("unit"),
                    v["source_label"],
                    v["number"],
                    v["observed"],
                    collected,
                )
            )
        if v["performance"]:
            figures = v["performance"]
            performance.append(
                (
                    project.organization_id,
                    "import",
                    row.id,
                    project.id,
                    "query_page" if v["page"] else "query",
                    v["observed"] or body.period_start,
                    v["observed"] or body.period_end,
                    v["prepared"].text,
                    v["prepared"].normalized,
                    v["page"],
                    url_hash(v["page"]) if v["page"] else None,
                    figures.get("clicks"),
                    figures.get("impressions"),
                    figures.get("position"),
                    figures.get("ctr_reported"),
                )
            )
    # COPY: 15,000 metric values took 4.3 s as INSERT statements and 1.4 s this way (measured).
    if observations:
        copy_rows(session, SearchMetricObservation.__tablename__, OBSERVATION_COLUMNS, observations)
    if performance:
        copy_rows(session, SearchPerformanceRow.__tablename__, PERFORMANCE_COLUMNS, performance)
    listed = 0
    if keyword_list is not None:
        listed = kw.add_to_list(session, keyword_list, list(set(inserted.ids.values())), user_id)
    summary = _summary(checked, inserted.existing, len(_keys(checked))) | {
        "addedKeywords": inserted.added,
        "addedToList": listed,
        "listId": str(keyword_list.id) if keyword_list else None,
    }
    row.status = "committed"
    row.staged_file = None
    row.error = None
    row.column_mapping = body.column_mapping
    row.declared_source = body.declared_source
    row.period_start = body.period_start
    row.period_end = body.period_end
    row.result = summary
    row.invalid_rows = checked.invalid
    row.committed_at = now()
    if run is not None:
        run.status = "completed"
        run.error = None
        run.finished_at = now()
        run.lease_owner = None
        run.lease_expires_at = None
        run.summary = {
            "validRows": len(checked.valid),
            "addedKeywords": inserted.added,
            "seconds": round(time.perf_counter() - started, 1),
        }
    audit(
        session,
        None,
        "import.committed",
        organization_id=project.organization_id,
        actor_user_id=user_id,
        project_id=project.id,
        target_type="search_import",
        target_id=row.id,
        detail={
            "fileName": row.file_name,
            "validRows": len(checked.valid),
            "invalidRows": checked.invalid_count,
            "addedKeywords": inserted.added,
            "metricValues": sum(checked.metric_counts.values()),
            "performanceRows": checked.performance_rows,
            "inWorker": run is not None,
        },
    )
    session.commit()
    return import_detail(session, project, row)


# The worker's part -------------------------------------------------------------------------------


def _run_import_id(run: SearchRun) -> uuid.UUID | None:
    try:
        return uuid.UUID(str((run.params or {}).get("importId")))
    except ValueError:
        return None


def execute(session: Session, run: SearchRun) -> None:
    """Imports a queued file (app.search.jobs). Commits. A file that cannot be imported (no valid row,
    the project's keyword limit, a deleted list) goes back to waiting with the reason, and can be
    imported again without uploading it again."""
    import_id = _run_import_id(run)
    row = None
    if import_id is not None:
        row = session.scalar(
            select(SearchImport)
            .where(
                SearchImport.id == import_id,
                SearchImport.organization_id == run.organization_id,
                SearchImport.project_id == run.project_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    project = session.get(SearchProject, run.project_id) if run.project_id else None
    if row is None or project is None or row.status != "importing":
        release(session, run, "The file is no longer waiting to be imported.")
        return
    try:
        body = ImportCommit.model_validate(run.params.get("commit"))
        keyword_list = None
        if body.list_id:
            try:
                keyword_list = kw.get_list(session, project, body.list_id)
            except ApiError:
                raise ApiError(
                    409, "list_deleted", "The keyword list chosen for the import was deleted."
                ) from None
        _apply(session, project, row, body, keyword_list, run.requested_by, run)
    except ApiError as refused:
        session.rollback()
        release(session, run, refused.message)


def release(session: Session, run: SearchRun, message: str) -> None:
    """Ends a queued import that could not be completed: the run fails and the file goes back to
    waiting, with the reason. Commits."""
    import_id = _run_import_id(run)
    if import_id is not None:
        session.execute(
            update(SearchImport)
            .where(
                SearchImport.id == import_id,
                SearchImport.organization_id == run.organization_id,
                SearchImport.status == "importing",
            )
            .values(status="staged", error=message[:500])
        )
    session.execute(
        update(SearchRun)
        .where(SearchRun.id == run.id, SearchRun.status.in_(("queued", "running")))
        .values(
            status="failed", error=message[:500], finished_at=now(), lease_owner=None, lease_expires_at=None
        )
    )
    audit(
        session,
        None,
        "import.failed",
        organization_id=run.organization_id,
        actor_user_id=run.requested_by,
        project_id=run.project_id,
        target_type="search_import",
        target_id=import_id,
        detail={"runId": str(run.id), "error": message[:200]},
        outcome="failed",
    )
    session.commit()


def template(file_format: str, kind: str | None = None) -> tuple[bytes, str]:
    header = TEMPLATES[kind] if kind else TEMPLATE_HEADER
    if file_format == "xlsx":
        sheet = "Search performance" if kind == "performance" else "Keywords"
        return write_xlsx([(sheet, header, [])]), (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    return write_csv(header, []), "text/csv; charset=utf-8"


def field_guide() -> list[dict]:
    """What each importable field accepts, for the column mapping screen."""
    accepts = {
        "keyword": "The keyword or query. Required.",
        "search_volume": "Monthly searches as the file states them: 1200, 1.2K, or a range such as 1K-10K.",
        "keyword_difficulty": "A difficulty score from 0 to 100, as the file's tool states it.",
        "cpc": "Cost per click, with a currency symbol or code if the file has one.",
        "competition": "Low, Medium or High, a value from 0 to 1, or an index from 0 to 100.",
        "intent": "The file's own intent label. Kept as stated; ZoiQuest classifies intent separately.",
        "country": "A two-letter country code such as US. Without it, the project's country is used.",
        "language": "A language code such as en. Without it, the project's language is used.",
        "source": "Where the row's figures come from, such as a tool's name.",
        "date": "The date the figures are for, written as YYYY-MM-DD.",
        "clicks": "Clicks, a whole number.",
        "impressions": "Impressions, a whole number.",
        "ctr": "Click-through rate as a percentage (3.5%) or a fraction (0.035).",
        "position": "Average position, 1 or more.",
        "page": "The page address the figures are for (http or https).",
    }
    return [{"field": f, "accepts": accepts[f]} for f in IMPORT_FIELDS]
