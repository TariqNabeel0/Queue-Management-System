import csv
import io
from collections import Counter
from dataclasses import dataclass
from pathlib import PureWindowsPath

from fastapi import UploadFile

from app.errors import APIError
from app.services.phone_validation import normalize_phone

CSV_MAX_BYTES = 2 * 1024 * 1024
CSV_MAX_ROWS = 10_000
CSV_TYPES = {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain", "application/octet-stream"}


@dataclass
class ParsedRow:
    row: int
    original: str
    normalized: str | None
    reason: str | None = None


@dataclass
class ParsedCSV:
    filename: str
    rows: list[ParsedRow]
    duplicate_count: int


def parse_csv(file: UploadFile) -> ParsedCSV:
    filename = PureWindowsPath(file.filename or "").name
    media_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if not filename.lower().endswith(".csv") or media_type not in CSV_TYPES:
        raise APIError(415, "invalid_file_type", "Upload a CSV file")
    data = file.file.read(CSV_MAX_BYTES + 1)
    if len(data) > CSV_MAX_BYTES:
        raise APIError(413, "file_too_large", "CSV exceeds the 2 MiB file limit")
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise APIError(422, "invalid_csv", "CSV must be UTF-8") from None
    if "\x00" in decoded:
        raise APIError(422, "invalid_csv", "CSV contains a null character")
    reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
    rows = []
    try:
        headers = next((fields for fields in reader if fields), [])
        columns = [name.strip() for name in headers]
        if len(set(columns)) != len(columns) or "phone_number" not in columns:
            raise APIError(422, "invalid_csv_header", "CSV requires one phone_number column and unique headers")
        position = columns.index("phone_number")
        while True:
            row_number = reader.line_num + 1
            fields = next(reader, None)
            if fields is None:
                break
            if not fields:
                continue
            if len(rows) >= CSV_MAX_ROWS:
                raise APIError(413, "too_many_rows", f"CSV exceeds the {CSV_MAX_ROWS}-row limit")
            if len(fields) != len(columns):
                raise APIError(422, "invalid_csv", f"Wrong number of columns at line {row_number}")
            original = fields[position]
            try:
                if len(original) > 128:
                    raise ValueError("Phone number input exceeds 128 characters")
                rows.append(ParsedRow(row_number, original, normalize_phone(original)))
            except ValueError as error:
                rows.append(ParsedRow(row_number, original, None, str(error)))
    except csv.Error as error:
        raise APIError(422, "invalid_csv", f"Malformed CSV near line {reader.line_num}") from error
    if not rows:
        raise APIError(422, "empty_csv", "CSV must contain at least one data row")
    counts = Counter(row.normalized for row in rows if row.normalized is not None)
    return ParsedCSV(filename, rows, sum(count - 1 for count in counts.values()))

