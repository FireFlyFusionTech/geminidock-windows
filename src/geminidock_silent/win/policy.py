"""Document, account and mount checks shared by the Windows adapters."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from ..contracts import DockError, digest


def route_of(value):
    """None for other documents, empty string for the Gemini landing page."""
    url = urlsplit(value)
    if url.scheme != "https" or url.netloc != "gemini.google.com":
        return None
    path = re.fullmatch(r"/(?:u/\d+/)?app(?:/([a-zA-Z0-9_-]{6,}))?/?", url.path)
    if not path:
        raise DockError("UNKNOWN_ROUTE")
    return path[1] or ""


def unique(items, reason):
    if len(items) != 1:
        raise DockError(reason, count=len(items))
    return items[0]


def exact_folder(text, path):
    normalized = text.replace("/", "\\").replace("\u00a0", " ")
    return bool(
        re.search(
            r"(?<![\w:\\])" + re.escape(str(path)) + r"\\?[ \t]*(?=$|[\r\n,，、)\]）])",
            normalized,
            re.IGNORECASE,
        )
    )


def account_for(accounts, mount, links):
    matches = []
    for key, data in accounts.items():
        routes = {s.removeprefix("c_") for s in data.get("byChat", {})}
        if routes.intersection(links):
            if mount not in [Path(x) for x in data.get("mounted", [])]:
                raise DockError("ACCOUNT_UNVERIFIED")
            matches.append(digest(key))
    return unique(matches, "ACCOUNT_UNVERIFIED")
