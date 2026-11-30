import re
from urllib.parse import unquote

import httpx


def normalize_url(value: str) -> str:
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("URL contains control characters.")
    try:
        url = httpx.URL(value.strip())
    except httpx.InvalidURL:
        raise ValueError("Invalid URL.") from None
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise ValueError("Only credential-free HTTP(S) URLs are supported.")
    if "\\" in value or "%" in url.host:
        raise ValueError("Ambiguous URL host.")
    return str(url.copy_with(fragment=None))


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    candidate = unquote(value.strip()).lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi:"):
        if candidate.startswith(prefix):
            candidate = candidate[len(prefix) :].strip()
            break
    return candidate if re.fullmatch(r"10\.\d{4,9}/\S+", candidate) else None
