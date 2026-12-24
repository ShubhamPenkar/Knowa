"""Read a customer table from a link: a shared Google Sheet, or any public CSV or Excel file.

The server fetches whatever link an owner pastes, so the link is checked first:
https only, on the normal port, to a host whose every address is public, and the
same again for each redirect. Downloads are capped in size and time.
"""

from __future__ import annotations

import io
import ipaddress
import re
import socket
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
import pandas as pd

from app.services.excel import ExcelError, excel_to_csv, is_excel

MAX_BYTES = 50 * 1024 * 1024
TIMEOUT = 30.0
MAX_REDIRECTS = 5
SHEET = re.compile(r"^/spreadsheets/d/([A-Za-z0-9_-]{20,})")


class LinkError(ValueError):
    """A sentence the owner can act on."""


def csv_url(url: str) -> str:
    """Turn a Google Sheets link into its CSV download; leave other links alone."""
    url = (url or "").strip()
    parts = urlparse(url)
    if parts.hostname == "docs.google.com":
        m = SHEET.match(parts.path)
        if m and "/pub" not in parts.path:
            gid = (parse_qs(parts.query).get("gid") or parse_qs(parts.fragment).get("gid") or [None])[0]
            tail = f"&gid={gid}" if gid and gid.isdigit() else ""
            return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv{tail}"
    return url


def _check(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        raise LinkError("Use a link that starts with https://")
    if parts.port not in (None, 443) or parts.username or parts.password:
        raise LinkError("That link can't be used. Paste the sheet's normal share link.")
    try:
        found = socket.getaddrinfo(parts.hostname, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise LinkError("Knowa couldn't find that website. Check the link.") from None
    for *_, address in found:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast:
            raise LinkError("That link points to a private address, which Knowa won't open.")


def fetch_table(url: str) -> pd.DataFrame:
    """Download the link and read it as a table, or raise LinkError."""
    url = csv_url(url)
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check(url)
            with client.stream("GET", url, headers={"Accept": "text/csv,*/*"}) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                if r.status_code in (401, 403, 404):
                    raise LinkError(
                        "Knowa can't open that link. For a Google Sheet, set sharing to "
                        "'Anyone with the link can view'."
                    )
                if r.status_code >= 400:
                    raise LinkError(f"The link answered with an error ({r.status_code}). Try again later.")
                if "html" in r.headers.get("content-type", ""):
                    raise LinkError(
                        "That link opens a web page, not a table. For a Google Sheet, set sharing "
                        "to 'Anyone with the link can view'. Other links must go straight to a CSV or Excel file."
                    )
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise LinkError("That file is over 50 MB. Share a smaller sheet.")
                break
        else:
            raise LinkError("That link redirects too many times.")
    content = bytes(body)
    try:
        if is_excel(content):
            content, _ = excel_to_csv(content)
        df = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False, na_values=[""])
    except ExcelError as e:
        raise LinkError(str(e)) from None
    except (pd.errors.ParserError, UnicodeDecodeError, ValueError):
        raise LinkError("Knowa couldn't read that file as a table. It needs to be CSV or Excel.") from None
    df.columns = [str(c).strip() for c in df.columns]
    if df.empty or len(df.columns) < 2:
        raise LinkError("That sheet looks empty. It needs a header row and at least one customer.")
    return df
