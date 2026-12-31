"""Search Intelligence logic without the database: keyword text, intent rules, clustering, import
value parsing and safe spreadsheet reading and writing. All keywords here are synthetic test data."""

import io
import random
import tracemalloc
import zipfile
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import numpy as np
import pytest
from openpyxl import Workbook, load_workbook
from scipy import sparse

from app.search import clustering, intent, topics
from app.search import text as kt
from app.search.files import (
    STAGED_MAGIC,
    ErrorValue,
    FileRefused,
    Formula,
    Table,
    TooLong,
    csv_text,
    pack_table,
    read_table,
    unpack_table,
    write_csv,
    write_xlsx,
)
from app.search.imports import (
    Invalid,
    parse_competition,
    parse_cpc,
    parse_ctr,
    parse_difficulty,
    parse_position,
    parse_volume,
    suggest_mapping,
)
from app.search.settings import SearchSettings

SETTINGS = SearchSettings()


# Keyword text -----------------------------------------------------------------------------------


def test_normalize_keeps_meaningful_punctuation():
    assert kt.normalize("  Best   TRAIL Shoes!! ") == "best trail shoes"
    assert kt.normalize("C++ tutorial") == "c++ tutorial"
    assert kt.normalize("node.js \u2013 guide") == "node.js - guide"
    assert kt.normalize("\u201cquoted\u201d") == "quoted"
    assert kt.normalize("???") == ""


def test_variant_key_groups_word_order_plurals_and_stopwords():
    a = kt.variant_key("shoes for trail running", "en")
    b = kt.variant_key("trail running shoe", "en")
    c = kt.variant_key("the trail running shoes", "en")
    assert a == b == c
    assert kt.variant_key("trail running socks", "en") != a


def test_pair_similarity_is_symmetric_and_bounded():
    same = kt.pair_similarity("trail running shoes", "trail running shoes", "en")
    near = kt.pair_similarity("trail running shoes", "running shoes for trails", "en")
    far = kt.pair_similarity("trail running shoes", "chocolate cake recipe", "en")
    assert same == pytest.approx(1.0)
    assert 0.3 < near < 1.0
    assert far < 0.1
    assert near == pytest.approx(kt.pair_similarity("running shoes for trails", "trail running shoes", "en"))


# Intent -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("keyword", "expected"),
    [
        ("how to clean trail shoes", "informational"),
        ("buy trail shoes", "transactional"),
        ("best trail shoes 2026", "commercial"),
        ("trail shoes vs hiking boots", "commercial"),
        ("trailco login", "navigational"),
        ("trail shoes", "unknown"),
    ],
)
def test_intent_rules(keyword, expected):
    result = intent.classify(kt.normalize(keyword), "en")
    assert result.intent == expected, result.detail
    if expected == "unknown":
        assert result.detail["reason"] == "no_rule_matched"
    else:
        assert result.detail["matched"], "every classification names the rules that matched"
        assert result.margin is not None


def test_intent_close_scores_are_ambiguous_with_candidates():
    result = intent.classify("buy best trail shoes review", "en")
    assert result.intent in ("ambiguous", "transactional", "commercial")
    detail = result.detail
    assert set(detail["scores"]) >= {"transactional", "commercial"}
    if result.intent == "ambiguous":
        assert detail["reason"] == "close_scores" and len(detail["candidates"]) == 2


def test_intent_brand_terms_are_navigational():
    result = intent.classify("trailco shoes", "en", brand_terms=["TrailCo"])
    assert result.intent == "navigational"
    assert any(m["rule"].startswith("nav:brand:") for m in result.detail["matched"])


def test_intent_unsupported_language_is_unknown_not_guessed():
    result = intent.classify("comprar zapatillas", "es")
    assert result.intent == "unknown"
    assert result.detail["reason"] == "no_rules_for_language"


# Clustering and topics --------------------------------------------------------------------------


def test_clustering_groups_similar_keywords_and_explains_each_member():
    texts = [
        "trail running shoes",
        "best trail running shoes",
        "trail running shoes for women",
        "chocolate cake recipe",
        "easy chocolate cake recipe",
        "garden hose reel",
    ]
    groups, _ = clustering.group(texts, "en", 0.45, [0] * len(texts))
    by_lead = {texts[lead]: sorted(texts[m] for m, _ in members) for lead, members in groups}
    shoes = next(v for k, v in by_lead.items() if "shoes" in k)
    cake = next(v for k, v in by_lead.items() if "cake" in k)
    assert set(shoes) == {"trail running shoes", "best trail running shoes", "trail running shoes for women"}
    assert set(cake) == {"chocolate cake recipe", "easy chocolate cake recipe"}
    assert not any("garden hose reel" in members for members in by_lead.values())  # no similar keyword
    for _, members in groups:
        for _, similarity in members:
            assert 0 < similarity <= 1.0001


def families(count: int) -> list[str]:
    """Keywords in fours, about subjects that share no words: many groups with many different words."""
    rng = random.Random(3)  # noqa: S311 - test keywords
    word = lambda: "".join(rng.choice("abcdefghiklmnoprstu") for _ in range(rng.randint(4, 9)))  # noqa: E731
    subjects = [f"{word()} {word()}" for _ in range(count // 4)]
    return sorted(way.format(s) for s in subjects for way in ("{}", "best {}", "{} price", "{} near me"))


def test_topics_of_many_different_keywords_need_little_memory():
    """One table of all groups by all word features took 1.3 GB for 10,000 such keywords, held twice."""
    texts = families(2000)
    groups, vectors = clustering.group(texts, "en", 0.45, [0] * len(texts))
    members = [[m for m, _ in found] for _, found in groups]
    whole = np.vstack([np.asarray(vectors.matrix[m].sum(axis=0)).ravel() for m in members])
    norms = np.linalg.norm(whole, axis=1)
    whole = sparse.csr_matrix(whole / np.where(norms == 0, 1.0, norms)[:, None])

    tracemalloc.start()
    rows = topics.centroids(vectors, members)
    _, most = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # The same numbers, to the last bit, so the same topics.
    assert rows.shape == whole.shape == (len(groups), len(vectors.vocabulary)) and len(groups) > 400
    assert np.array_equal(rows.indptr, whole.indptr) and np.array_equal(rows.indices, whole.indices)
    assert rows.data.tobytes() == whole.data.tobytes()
    assert most < len(groups) * len(vectors.vocabulary) * 8 / 10


def test_topic_name_uses_the_common_words():
    # A pair of words in at least 60% of the keywords; ties are broken alphabetically.
    assert topics.topic_name(["trail running shoes", "best trail running shoes", "trail shoes"], "en") == (
        "running shoes"
    )
    assert topics.topic_name(["waterproof jacket", "waterproof jackets men", "rain jacket"], "en") == (
        "waterproof jacket"
    )
    # No common pair: the word in the most keywords.
    assert topics.topic_name(["red shoes", "shoes sale", "blue shoes"], "en") == "shoes"


# Import values ----------------------------------------------------------------------------------


def test_volume_ranges_and_suffixes():
    assert parse_volume("1,200") == (Decimal(1200), Decimal(1200), None)
    assert parse_volume("1.5K") == (Decimal(1500), Decimal(1500), None)
    assert parse_volume("1K-10K") == (Decimal(1000), Decimal(10000), "1K-10K")  # a range keeps its text
    low, high, text = parse_volume("10K+")
    assert low is None and high is None and text == "10K+"
    with pytest.raises(Invalid):
        parse_volume("1.200")  # ambiguous: a decimal point or a thousands separator


def test_metric_parsers_refuse_out_of_range_values():
    assert parse_difficulty("45") == Decimal(45)
    with pytest.raises(Invalid):
        parse_difficulty("140")
    assert parse_cpc("$1.20") == (Decimal("1.20"), "USD")
    assert parse_cpc("0,85 \u20ac") == (Decimal("0.85"), "EUR")
    assert parse_competition("high") == (None, "High", "level")
    assert parse_competition("0.4") == (Decimal("0.4"), None, "0-1")
    assert parse_competition("40") == (Decimal(40), None, "0-100")
    assert parse_ctr("4.5%") == pytest.approx(0.045)
    assert parse_ctr("0.045") == pytest.approx(0.045)
    with pytest.raises(Invalid):
        parse_position("0")


def test_header_suggestions():
    mapping = suggest_mapping(
        ["Keyword", "Avg. monthly searches", "KD", "CPC (USD)", "Clicks", "Impressions"]
    )
    assert mapping["keyword"] == 0
    assert mapping["search_volume"] == 1
    assert mapping["keyword_difficulty"] == 2
    assert mapping["cpc"] == 3
    assert mapping["clicks"] == 4 and mapping["impressions"] == 5


# Reading files safely ---------------------------------------------------------------------------


def _xlsx(rows: list[list], formula: str | None = None) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    if formula:
        sheet["C2"] = formula
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_csv_encodings_and_delimiters():
    table = read_table("k.csv", "keyword;volume\ncaf\u00e9 cr\u00e8me;10\n".encode("utf-8-sig"), SETTINGS)
    assert table.delimiter == ";" and table.header == ["keyword", "volume"]
    assert table.rows[0] == ["caf\u00e9 cr\u00e8me", "10"]
    legacy = read_table("k.csv", "keyword,volume\ncaf\u00e9,10\n".encode("cp1252"), SETTINGS)
    assert legacy.rows[0][0] == "caf\u00e9" and legacy.warnings


def test_xlsx_formulas_are_never_calculated():
    data = _xlsx([["keyword", "volume", "note"], ["trail shoes", 100, None]], formula="=SUM(1,2)")
    table = read_table("k.xlsx", data, SETTINGS)
    assert table.rows[0][:2] == ["trail shoes", 100]
    assert isinstance(table.rows[0][2], Formula)


def test_an_xlsx_file_with_too_many_filled_cells_is_refused_with_a_way_out():
    rows = [["keyword", "volume", "difficulty"]] + [[f"trail shoes {i}", i, None] for i in range(20)]
    data = _xlsx(rows)
    # 3 header cells and 2 filled cells in each of 20 rows; the empty cells do not count.
    assert len(read_table("k.xlsx", data, SearchSettings(xlsx_max_cells=43)).rows) == 20
    with pytest.raises(FileRefused, match="filled cells.*save it as CSV"):
        read_table("k.xlsx", data, SearchSettings(xlsx_max_cells=42))


def test_xlsx_error_cells_are_marked():
    book = Workbook()
    book.active.append(["keyword", "volume"])
    book.active.append(["trail shoes", "#N/A"])
    book.active["B2"].data_type = "e"
    out = io.BytesIO()
    book.save(out)
    table = read_table("k.xlsx", out.getvalue(), SETTINGS)
    assert isinstance(table.rows[0][1], ErrorValue)


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("k.xls", b"\xd0\xcf\x11\xe0" + b"\0" * 100, "old .xls"),
        ("k.xlsm", b"PK\x03\x04" + b"\0" * 100, "macros"),
        ("k.xlsx", b"not a zip at all", "not a valid XLSX"),
        ("k.csv", b"", "empty"),
        ("k.csv", b"keyword\n", "no data rows"),
        ("k.csv", b"key\x00word\nx\n", "binary data"),
    ],
)
def test_refused_files(name, data, message):
    with pytest.raises(FileRefused) as refused:
        read_table(name, data, SETTINGS)
    assert message.lower() in str(refused.value).lower()


def test_xlsx_with_macros_inside_is_refused():
    buffer = io.BytesIO(_xlsx([["keyword"], ["trail shoes"]]))
    with zipfile.ZipFile(buffer, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"\0" * 64)
    with pytest.raises(FileRefused) as refused:
        read_table("k.xlsx", buffer.getvalue(), SETTINGS)
    assert "macro" in str(refused.value).lower()


def test_xlsx_that_unpacks_too_large_is_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("xl/worksheets/sheet1.xml", "0" * (60 * 1024 * 1024))
    with pytest.raises(FileRefused):
        read_table("k.xlsx", buffer.getvalue(), SETTINGS)


def test_row_and_column_limits():
    small = SETTINGS.model_copy(update={"import_max_rows": 2, "import_max_columns": 2})
    with pytest.raises(FileRefused, match="rows"):
        read_table("k.csv", b"keyword\na\nb\nc\n", small)
    with pytest.raises(FileRefused, match="columns"):
        read_table("k.csv", b"a,b,c\n1,2,3\n", small)


# Writing files safely ---------------------------------------------------------------------------


def test_csv_export_neutralizes_formulas():
    assert csv_text('=HYPERLINK("http://x")').startswith("'=")
    assert csv_text("+1") == "'+1" and csv_text("-shoes") == "'-shoes" and csv_text("@sum") == "'@sum"
    assert csv_text("trail shoes") == "trail shoes"
    assert csv_text(None) == "" and csv_text(0) == "0"
    data = write_csv(["keyword"], [["=1+1"]]).decode("utf-8-sig")
    assert "'=1+1" in data


def test_xlsx_export_writes_text_never_formulas():
    data = write_xlsx([("Keywords", ["keyword", "volume"], [["=1+1", None], ["trail shoes", 10]])])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet
    book = load_workbook(io.BytesIO(data))
    rows = list(book.active.iter_rows(values_only=True))
    assert rows[1] == ("=1+1", None)  # text, and the missing value stays empty
    assert book.active["A2"].data_type == "s"


def test_dates_in_files():
    data = _xlsx([["keyword", "date"], ["trail shoes", date(2026, 11, 1)]])
    table = read_table("k.xlsx", data, SETTINGS)
    assert table.rows[0][1].date() == date(2026, 11, 1)


def test_a_staged_table_keeps_every_cell_as_read():
    book = Workbook()
    book.active.append(["keyword", "date", "volume", "note"])
    book.active.append(["trail running shoes", datetime(2026, 12, 1, 9, 30), 1300, "=1+1"])
    book.active.append(["hiking boots", date(2026, 12, 2), 2.5, None])
    out = io.BytesIO()
    book.save(out)
    table = read_table("k.xlsx", out.getvalue(), SearchSettings())
    packed = pack_table(table)
    assert packed.startswith(STAGED_MAGIC) and unpack_table(packed) == table
    cells = [
        datetime(2026, 12, 1, 9, 30),
        date(2026, 12, 2),
        time(8, 15),
        timedelta(hours=1, seconds=1),
        Formula("=SUM(A1:A2)"),
        ErrorValue("#N/A"),
        TooLong(3000),
        1.5,
        7,
        True,
        None,
        "plain",
    ]
    made = Table(
        "xlsx", [f"c{i}" for i in range(len(cells))], [cells], [2], sheet_name="Sheet", warnings=["kept"]
    )
    back = unpack_table(pack_table(made))
    assert back == made and [type(c) for c in back.rows[0]] == [type(c) for c in cells]
