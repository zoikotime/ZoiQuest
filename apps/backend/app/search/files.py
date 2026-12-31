"""Spreadsheet files: reading customers' CSV and XLSX uploads safely, and writing exports.

Reading
- CSV: the encoding is detected (UTF-8 with or without a byte-order mark, UTF-16 with one; anything
  else is read as Windows-1252 and the preview says so) and the delimiter is detected among comma,
  semicolon, tab and bar.
- XLSX: checked as a zip before it is opened (its unpacked size, compression ratio and number of
  parts), and refused when it holds macros or is encrypted or an old .xls file. It is opened
  read-only by openpyxl, whose XML parser is defusedxml, and no formula is ever calculated: a formula
  cell is kept as a marker and reported as an invalid value.
- Both: the number of rows and columns and the length of each cell are limited.

Writing
- CSV: a text cell that starts with = + - @ or a tab or carriage return gets a leading apostrophe,
  so a spreadsheet program shows it as text instead of running it as a formula.
- XLSX: written as SpreadsheetML directly, with every text a shared string, so a spreadsheet never
  takes one for a formula or an error value.
"""

import csv
import io
import itertools
import json
import math
import re
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from app.search.settings import SearchSettings

# openpyxl is imported where it is used: it takes 10 MB, and most processes never open a workbook.


class FileRefused(Exception):
    """A file that cannot be read. The message is shown to the user."""


@dataclass(frozen=True)
class Formula:
    text: str


@dataclass(frozen=True)
class TooLong:
    length: int


@dataclass(frozen=True)
class ErrorValue:
    text: str


@dataclass
class Table:
    file_format: str
    header: list[str]
    rows: list[list]  # data rows; each row's number in the file is in row_numbers
    row_numbers: list[int]
    encoding: str | None = None
    delimiter: str | None = None
    sheet_name: str | None = None
    warnings: list[str] = field(default_factory=list)


def detect_format(file_name: str, data: bytes) -> str:
    lower = file_name.lower()
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise FileRefused(
            "This is an old .xls workbook or an encrypted file. Save it as .xlsx without a password, or "
            "as CSV."
        )
    if data.startswith(b"PK\x03\x04"):
        if lower.endswith((".xlsm", ".xltm", ".xlsb")):
            raise FileRefused("Workbooks with macros are not accepted. Save it as .xlsx or CSV.")
        return "xlsx"
    if lower.endswith((".xlsx", ".xlsm", ".xls")):
        raise FileRefused("This file is not a valid XLSX workbook.")
    return "csv"


def check_file(file_name: str, data: bytes, settings: SearchSettings) -> tuple[str, int]:
    """The checks that need none of the file's cells. Returns its format and its size once unpacked."""
    if not data:
        raise FileRefused("The file is empty.")
    if len(data) > settings.upload_max_bytes:
        raise FileRefused(f"The file is larger than {settings.upload_max_bytes // (1024 * 1024)} MB.")
    if detect_format(file_name, data) == "xlsx":
        return "xlsx", check_zip(data, settings)
    return "csv", len(data)


def read_table(
    file_name: str, data: bytes, settings: SearchSettings, check: Callable[[], None] | None = None
) -> Table:
    """Reads a file into a table. A workbook takes long: check is called now and then, and may raise."""
    file_format, _ = check_file(file_name, data, settings)
    if file_format == "xlsx":
        return _read_xlsx(data, settings, check)
    return _read_csv(data, settings)


def _cell(value, settings: SearchSettings):
    if isinstance(value, str):
        value = value.strip()
        if len(value) > settings.import_max_cell_chars:
            return TooLong(len(value))
        return value or None
    return value


def _finish(fmt: str, raw_rows: list[tuple[int, list]], settings: SearchSettings, **extra) -> Table:
    """The first non-empty row is the header; empty rows are skipped; limits are checked."""
    rows = [(n, r) for n, r in raw_rows if any(c not in (None, "") for c in r)]
    if not rows:
        raise FileRefused("The file has no rows.")
    _, first = rows[0]
    width = max(len(r) for _, r in rows)
    if width > settings.import_max_columns:
        raise FileRefused(f"The file has more than {settings.import_max_columns} columns.")
    header: list[str] = []
    for index in range(width):
        value = first[index] if index < len(first) else None
        name = str(value).strip() if isinstance(value, str | int | float) and str(value).strip() else ""
        name = name[:100] or f"Column {index + 1}"
        while name in header:
            name = f"{name} ({index + 1})"
        header.append(name)
    data = rows[1:]
    if len(data) > settings.import_max_rows:
        raise FileRefused(
            f"The file has more than {settings.import_max_rows:,} rows. Split it into smaller files."
        )
    if not data:
        raise FileRefused("The file has a header row but no data rows.")
    padded = [r + [None] * (width - len(r)) for _, r in data]
    return Table(fmt, header, padded, [n for n, _ in data], **extra)


def _decode(data: bytes) -> tuple[str, str, list[str]]:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="strict"), "utf-8", []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16", []
    try:
        return data.decode("utf-8"), "utf-8", []
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
        return (
            text,
            "windows-1252",
            [
                "The file is not UTF-8, so it was read as Windows-1252. Check accented characters in the "
                "preview."
            ],
        )


def _read_csv(data: bytes, settings: SearchSettings) -> Table:
    try:
        text, encoding, warnings = _decode(data)
    except UnicodeDecodeError:
        raise FileRefused("The file's text encoding could not be read. Save it as UTF-8 CSV.") from None
    if "\x00" in text:
        raise FileRefused("The file contains binary data. Save it as CSV (UTF-8) or XLSX.")
    sample = text[:65536]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    csv.field_size_limit(max(settings.import_max_cell_chars * 4, 131072))
    rows: list[tuple[int, list]] = []
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        for number, row in enumerate(reader, start=1):
            if len(row) > settings.import_max_columns:
                raise FileRefused(f"Row {number} has more than {settings.import_max_columns} columns.")
            rows.append((number, [_cell(c, settings) for c in row]))
            if len(rows) > settings.import_max_rows + 50:
                break
    except csv.Error as error:
        raise FileRefused(f"The CSV file could not be read: {error}.") from None
    return _finish("csv", rows, settings, encoding=encoding, delimiter=delimiter, warnings=warnings)


def check_zip(data: bytes, settings: SearchSettings) -> int:
    """Refuses a workbook that is not safe to open. Returns how large it is unpacked."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, ValueError, OSError):
        raise FileRefused("This file is not a valid XLSX workbook.") from None
    if len(infos) > settings.xlsx_max_parts:
        raise FileRefused("The workbook has too many parts to be read safely.")
    unpacked = sum(i.file_size for i in infos)
    if unpacked > settings.xlsx_max_unpacked_bytes:
        raise FileRefused("The workbook is too large when unpacked to be read safely.")
    if unpacked > max(len(data), 1) * settings.xlsx_max_ratio:
        raise FileRefused("The workbook compresses far more than a normal spreadsheet and was not opened.")
    names = {i.filename.lower() for i in infos}
    if any(n.endswith("vbaproject.bin") for n in names):
        raise FileRefused("Workbooks with macros are not accepted. Save it as .xlsx or CSV.")
    if "[content_types].xml" not in names or "xl/workbook.xml" not in names:
        raise FileRefused("This file is not a valid XLSX workbook.")
    if any(i.flag_bits & 0x1 for i in infos):
        raise FileRefused("Encrypted workbooks are not accepted. Remove the password and try again.")
    return unpacked


def _read_xlsx(data: bytes, settings: SearchSettings, check: Callable[[], None] | None) -> Table:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(
            io.BytesIO(data), read_only=True, data_only=False, keep_links=False, keep_vba=False
        )
    except Exception:  # openpyxl raises many kinds of errors for damaged files
        raise FileRefused("The workbook could not be opened. Save it again as .xlsx or CSV.") from None
    try:
        visible = [ws for ws in workbook.worksheets if getattr(ws, "sheet_state", "visible") == "visible"]
        if not visible:
            raise FileRefused("The workbook has no visible worksheet.")
        sheet = visible[0]
        warnings = []
        if len(visible) > 1:
            warnings.append(
                f'The workbook has {len(visible)} sheets; only the first, "{sheet.title}", was read.'
            )
        rows: list[tuple[int, list]] = []
        filled = 0
        for number, row in enumerate(sheet.iter_rows(), start=1):
            if check is not None and number % 1000 == 0:
                check()
            cells = []
            for cell in row:
                kind = getattr(cell, "data_type", None)
                value = getattr(cell, "value", None)
                if value is not None:
                    filled += 1
                if kind == "f":
                    cells.append(Formula(str(value)[:200]))
                elif kind == "e":
                    cells.append(ErrorValue(str(value)[:50]))
                else:
                    cells.append(_cell(value, settings))
            if len(cells) > settings.import_max_columns and any(
                c is not None for c in cells[settings.import_max_columns :]
            ):
                raise FileRefused(f"Row {number} has more than {settings.import_max_columns} columns.")
            rows.append((number, cells[: settings.import_max_columns]))
            if filled > settings.xlsx_max_cells:
                raise FileRefused(
                    f"The workbook has more than {settings.xlsx_max_cells:,} filled cells, more than can be "
                    "read in time. Remove the columns you do not need, or save it as CSV, which is read "
                    "much faster and has no such limit."
                )
            if len(rows) > settings.import_max_rows + 50:
                break
        return _finish("xlsx", rows, settings, sheet_name=sheet.title[:100], warnings=warnings)
    finally:
        workbook.close()


# Staging ---------------------------------------------------------------------------------------

# A staged upload keeps its table as read, not the original file, so checking and importing it read
# compressed JSON instead of parsing the file again (a 50,000-row XLSX file took 14 s to parse).
STAGED_MAGIC = b"ZQ-TABLE-1\n"


def _pack_cell(value):
    if value is None or isinstance(value, str | bool | int | float):
        return value
    if isinstance(value, datetime):
        return {"t": "dt", "v": value.isoformat()}
    if isinstance(value, date):
        return {"t": "d", "v": value.isoformat()}
    if isinstance(value, time):
        return {"t": "tm", "v": value.isoformat()}
    if isinstance(value, timedelta):
        return {"t": "td", "v": value.total_seconds()}
    if isinstance(value, Formula):
        return {"t": "f", "v": value.text}
    if isinstance(value, ErrorValue):
        return {"t": "e", "v": value.text}
    if isinstance(value, TooLong):
        return {"t": "l", "v": value.length}
    return str(value)


_UNPACK = {
    "dt": datetime.fromisoformat,
    "d": date.fromisoformat,
    "tm": time.fromisoformat,
    "td": lambda v: timedelta(seconds=v),
    "f": Formula,
    "e": ErrorValue,
    "l": TooLong,
}


def _unpack_cell(value):
    return _UNPACK[value["t"]](value["v"]) if isinstance(value, dict) else value


def pack_table(table: Table) -> bytes:
    """The table as stored while its file waits to be imported: every cell keeps its type."""
    document = {
        "format": table.file_format,
        "header": table.header,
        "rows": [[_pack_cell(c) for c in row] for row in table.rows],
        "numbers": table.row_numbers,
        "encoding": table.encoding,
        "delimiter": table.delimiter,
        "sheet": table.sheet_name,
        "warnings": table.warnings,
    }
    return STAGED_MAGIC + zlib.compress(json.dumps(document, separators=(",", ":")).encode("utf-8"), 1)


def unpack_table(data: bytes) -> Table:
    document = json.loads(zlib.decompress(data[len(STAGED_MAGIC) :]))
    return Table(
        document["format"],
        document["header"],
        [[_unpack_cell(c) for c in row] for row in document["rows"]],
        document["numbers"],
        encoding=document["encoding"],
        delimiter=document["delimiter"],
        sheet_name=document["sheet"],
        warnings=document["warnings"],
    )


# Writing ---------------------------------------------------------------------------------------

_RISKY = ("=", "+", "-", "@", "\t", "\r")


def csv_text(value) -> str:
    # Text first: most cells are text, and this runs once per cell of an export.
    if type(value) is str:
        text = value
    elif value is None:
        return ""
    elif isinstance(value, bool):
        return "true" if value else "false"
    elif isinstance(value, int):
        return str(value)
    elif isinstance(value, float):
        return repr(value)
    elif isinstance(value, datetime | date):
        return value.isoformat()
    else:
        text = str(value)
    return "'" + text if text.startswith(_RISKY) else text


def write_csv(header: list[str], rows) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(map(csv_text, header))
    for row in rows:
        writer.writerow(map(csv_text, row))
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


# XLSX exports are written as SpreadsheetML directly: openpyxl, which reads the uploads, took 130 s
# to write 50,000 keywords (1.35 million cells) through its cell objects; this takes a few seconds.
# Every text is a shared string, so a spreadsheet never takes it for a formula or an error value,
# whatever it starts with. Numbers and booleans are typed cells, and a missing value is no cell.
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_NOT_IN_SHEET_NAME = re.compile(r"[\[\]:*?/\\]")
_MAX_CELL_TEXT = 32_767  # Excel's limit for one cell
_STYLES = (
    f'{_HEAD}<styleSheet xmlns="{_MAIN}"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font>'
    '</fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill '
    'patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/>'
    '<diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" '
    'borderId="0"/></cellStyleXfs><cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" '
    'xfId="0"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
    "</cellStyles></styleSheet>"
)


def _xml(text: str) -> str:
    if "&" in text:
        text = text.replace("&", "&amp;")
    if "<" in text:
        text = text.replace("<", "&lt;")
    if ">" in text:
        text = text.replace(">", "&gt;")
    return text


def _sheet_names(titles: list[str]) -> list[str]:
    """Names Excel accepts: at most 31 characters, none of []:*?/\\, and each different."""
    names: list[str] = []
    for number, title in enumerate(titles, 1):
        base = (
            _NOT_IN_SHEET_NAME.sub(" ", _NOT_XML.sub("", title)).strip().strip("'")[:31] or f"Sheet {number}"
        )
        name, extra = base, 1
        while name.lower() in {n.lower() for n in names}:
            extra += 1
            name = f"{base[:25]} ({extra})"
        names.append(name)
    return names


def _cell_text(value) -> str:
    text = value if type(value) is str else value.isoformat() if isinstance(value, date) else str(value)
    if _NOT_XML.search(text):
        text = _NOT_XML.sub("", text)
    return text[:_MAX_CELL_TEXT]


def write_xlsx(sheets: list[tuple[str, list[str], list[list]]]) -> bytes:
    from openpyxl.utils import get_column_letter

    names = _sheet_names([title for title, _, _ in sheets])
    strings: dict[str, int] = {}
    references = 0
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{_TYPE}.worksheet+xml"/>'
            for n in range(1, len(sheets) + 1)
        )
        archive.writestr(
            "[Content_Types].xml",
            f'{_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPE}.sheet.main+xml"/>{overrides}'
            f'<Override PartName="/xl/styles.xml" ContentType="{_TYPE}.styles+xml"/>'
            f'<Override PartName="/xl/sharedStrings.xml" ContentType="{_TYPE}.sharedStrings+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            f'{_HEAD}<Relationships xmlns="{_PACKAGE_RELS}"><Relationship Id="rId1" '
            f'Type="{_RELS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        listed = "".join(
            f'<sheet name="{_xml(name).replace(chr(34), "&quot;")}" sheetId="{n}" r:id="rId{n}"/>'
            for n, name in enumerate(names, 1)
        )
        archive.writestr(
            "xl/workbook.xml",
            f'{_HEAD}<workbook xmlns="{_MAIN}" xmlns:r="{_RELS}"><sheets>{listed}</sheets></workbook>',
        )
        count = len(sheets)
        links = "".join(
            f'<Relationship Id="rId{n}" Type="{_RELS}/worksheet" Target="worksheets/sheet{n}.xml"/>'
            for n in range(1, count + 1)
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'{_HEAD}<Relationships xmlns="{_PACKAGE_RELS}">{links}'
            f'<Relationship Id="rId{count + 1}" Type="{_RELS}/styles" Target="styles.xml"/>'
            f'<Relationship Id="rId{count + 2}" Type="{_RELS}/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        )
        archive.writestr("xl/styles.xml", _STYLES)
        for n, (_, header, rows) in enumerate(sheets, 1):
            width = max([len(header), *map(len, rows)])
            letters = [get_column_letter(i) for i in range(1, width + 1)]
            with archive.open(f"xl/worksheets/sheet{n}.xml", "w") as part:
                # The size up front, so a reader knows every row's width even when its last cells are empty.
                size = f"A1:{letters[-1]}{len(rows) + 1}" if letters else "A1"
                part.write(f'{_HEAD}<worksheet xmlns="{_MAIN}"><dimension ref="{size}"/><sheetData>'.encode())
                piece: list[str] = []
                for number, row in enumerate(itertools.chain((header,), rows), 1):
                    piece.append(f'<row r="{number}">')
                    for letter, value in zip(letters, row, strict=False):
                        if value is None:
                            continue
                        kind = type(value)
                        if kind is bool:
                            piece.append(f'<c r="{letter}{number}" t="b"><v>{int(value)}</v></c>')
                            continue
                        if kind is int or (kind is float and math.isfinite(value)):
                            piece.append(f'<c r="{letter}{number}"><v>{value!r}</v></c>')
                            continue
                        if kind is Decimal and value.is_finite():
                            piece.append(f'<c r="{letter}{number}"><v>{value:f}</v></c>')
                            continue
                        text = _cell_text(value)
                        index = strings.get(text)
                        if index is None:
                            index = strings[text] = len(strings)
                        references += 1
                        piece.append(f'<c r="{letter}{number}" t="s"><v>{index}</v></c>')
                    piece.append("</row>")
                    if len(piece) > 20_000:
                        part.write("".join(piece).encode())
                        piece.clear()
                piece.append("</sheetData></worksheet>")
                part.write("".join(piece).encode())
        with archive.open("xl/sharedStrings.xml", "w") as part:
            piece = [f'{_HEAD}<sst xmlns="{_MAIN}" count="{references}" uniqueCount="{len(strings)}">']
            for text in strings:  # in the order of their numbers
                space = ' xml:space="preserve"' if text != text.strip() else ""
                piece.append(f"<si><t{space}>{_xml(text)}</t></si>")
                if len(piece) > 20_000:
                    part.write("".join(piece).encode())
                    piece.clear()
            piece.append("</sst>")
            part.write("".join(piece).encode())
    return out.getvalue()
