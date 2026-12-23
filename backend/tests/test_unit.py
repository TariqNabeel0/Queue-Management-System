from io import BytesIO

import pytest
from starlette.datastructures import Headers, UploadFile

from app.errors import APIError
from app.services.csv_service import CSV_MAX_BYTES, CSV_MAX_ROWS, parse_csv
from app.services.phone_validation import normalize_phone


@pytest.mark.parametrize(("value", "phone"), [
    ("+14155550101", "+14155550101"),
    ("  +1 (415) 555-0101  ", "+14155550101"),
    ("+91.98765.43210", "+919876543210"),
    ("+12345678", "+12345678"),
    ("+123456789012345", "+123456789012345"),
])
def test_phone_normalization(value, phone):
    assert normalize_phone(value) == phone


@pytest.mark.parametrize(("value", "message"), [
    ("", "required"),
    ("( )", "required"),
    ("14155550101", "international"),
    ("+04155550101", "international"),
    ("+1234", "short"),
    ("+1234567890123456", "long"),
    ("+1-415-FLOWERS", "characters"),
    ("+１４１５５５５０１０１", "characters"),
    ("+1🙃4155550101", "characters"),
])
def test_invalid_phone(value, message):
    with pytest.raises(ValueError, match=message):
        normalize_phone(value)


def upload(payload, filename="calls.csv", media_type="text/csv"):
    return UploadFile(BytesIO(payload), filename=filename, headers=Headers({"Content-Type": media_type}))


@pytest.mark.parametrize(("payload", "status", "code"), [
    (b"", 422, "invalid_csv_header"),
    (b"phone_number\n", 422, "empty_csv"),
    (b"+14155550101\n", 422, "invalid_csv_header"),
    (b"number\n+14155550101\n", 422, "invalid_csv_header"),
    (b"phone_number,phone_number\n+14155550101,+14155550101\n", 422, "invalid_csv_header"),
    (b'phone_number\n"unclosed\n', 422, "invalid_csv"),
    (b"phone_number\n+14155550101,extra\n", 422, "invalid_csv"),
    (b"phone_number\n\xff\n", 422, "invalid_csv"),
    (b"phone_number\n\x00\n", 422, "invalid_csv"),
    (b"x" * (CSV_MAX_BYTES + 1), 413, "file_too_large"),
    (b"phone_number\n" + b"+14155550101\n" * (CSV_MAX_ROWS + 1), 413, "too_many_rows"),
])
def test_rejected_csv(payload, status, code):
    with pytest.raises(APIError) as error:
        parse_csv(upload(payload))
    assert (error.value.status_code, error.value.detail["code"]) == (status, code)


@pytest.mark.parametrize(("filename", "media_type"), [("calls.exe", "text/csv"), ("calls.csv", "image/png")])
def test_file_type(filename, media_type):
    with pytest.raises(APIError) as error:
        parse_csv(upload(b"phone_number\n", filename, media_type))
    assert error.value.status_code == 415


def test_csv_physical_lines_and_duplicates():
    payload = '\ufeffnote, phone_number\r\n"first\r\nline",+14155550101\r\n\r\nother,bad\r\nlast,+1 (415) 555-0101\r\n'
    result = parse_csv(upload(payload.encode(), "C:\\private\\calls.csv"))
    assert result.filename == "calls.csv"
    assert [(row.row, row.normalized) for row in result.rows] == [(2, "+14155550101"), (5, None), (6, "+14155550101")]
    assert result.duplicate_count == 1


def test_csv_limit_inclusive():
    result = parse_csv(upload(b"phone_number\n" + b"+14155550101\n" * CSV_MAX_ROWS))
    assert len(result.rows) == CSV_MAX_ROWS

