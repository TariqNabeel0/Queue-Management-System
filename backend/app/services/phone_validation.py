import re

SEPARATORS = str.maketrans("", "", " \t().-")

def normalize_phone(value: str) -> str:
    normalized = value.strip().translate(SEPARATORS)
    if not normalized:
        raise ValueError("Phone number is required")
    if re.fullmatch(r"\+?[0-9]+", normalized) is None:
        raise ValueError("Phone number contains invalid characters")
    if not normalized.startswith("+") or normalized[1] == "0":
        raise ValueError("Use international format with + and a country code")
    if len(normalized) < 9:
        raise ValueError("Phone number is too short")
    if len(normalized) > 16:
        raise ValueError("Phone number is too long")
    return normalized

