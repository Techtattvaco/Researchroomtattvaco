"""Finding and downloading legitimate open-access full texts.

- ``open_access_links`` asks OpenAlex for every open-access location of a work (direct PDF links
  first, then landing pages), and optionally Unpaywall by DOI. Only copies the catalogues mark as
  open access are used: nothing is scraped from behind a paywall.
- ``safe_download`` fetches a URL from the server with guards against misuse:
  only http/https; every host (including each redirect) must resolve to a public internet
  address, so a crafted link can't make the server reach private or internal systems; a size cap;
  timeouts; at most 5 redirects.
- ``pdf_link_in_html`` follows the standard ``citation_pdf_url`` tag that journal pages publish
  for their PDF, when a link leads to a web page instead of the file.
Nothing here logs page contents.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import urljoin, urlparse

import requests

from core.exceptions import ResearchRoomError

USER_AGENT = "ResearchRoom/1.0 (open-access full-text fetcher; +https://github.com/Techtattvaco/Researchroomtattvaco)"
TIMEOUT = (10, 45)  # connect, read
MAX_REDIRECTS = 5
OPENALEX_WORK = "https://api.openalex.org/works/{id}"
UNPAYWALL = "https://api.unpaywall.org/v2/{doi}"


class FetchError(ResearchRoomError):
    """A download that could not be done. The message is safe to show."""

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


@dataclass(frozen=True)
class Link:
    url: str
    kind: str          # "pdf" (a direct file link) or "page" (a landing page that may name the PDF)
    origin: str        # where we learned of it, e.g. "OpenAlex: arXiv" or "Unpaywall"
    license: str | None = None


@dataclass(frozen=True)
class Downloaded:
    url: str           # the final URL after redirects
    content_type: str
    data: bytes


@dataclass
class LinkReport:
    links: list[Link] = field(default_factory=list)
    is_open_access: bool | None = None
    notes: list[str] = field(default_factory=list)


# --- Safety ---------------------------------------------------------------------------------------


def _check_public(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError("Only http and https links can be fetched.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise FetchError(f"The host {parsed.hostname} could not be found.") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        if not address.is_global:
            raise FetchError(f"Refused to fetch from {parsed.hostname}: it is not a public internet address.")


def safe_download(url: str, *, max_bytes: int, session: requests.Session | None = None) -> Downloaded:
    """GET ``url`` within the guards above. Raises ``FetchError`` with a plain reason."""
    http = session or requests.Session()
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        _check_public(current)
        try:
            resp = http.get(current, headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,text/html;q=0.8,*/*;q=0.5"},
                            timeout=TIMEOUT, allow_redirects=False, stream=True)
        except requests.RequestException as exc:
            raise FetchError(f"Could not connect to {urlparse(current).hostname}.") from exc
        with resp:
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                current = urljoin(current, resp.headers["Location"])
                continue
            if resp.status_code != 200:
                raise FetchError(f"{urlparse(current).hostname} answered HTTP {resp.status_code}.")
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError(f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.")
            chunks, total = [], 0
            for chunk in resp.iter_content(64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise FetchError(f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.")
                chunks.append(chunk)
            return Downloaded(current, (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower(),
                              b"".join(chunks))
    raise FetchError("Too many redirects.")


# --- Where open-access copies are ---------------------------------------------------------------


def _arxiv_pdf(url: str | None) -> str | None:
    m = re.match(r"https?://(?:www\.)?arxiv\.org/abs/([^?#]+)", url or "")
    return f"https://arxiv.org/pdf/{m.group(1)}" if m else None


def open_access_links(*, openalex_id: str | None, doi: str | None, openalex_key: str | None = None,
                      unpaywall_email: str | None = None, session: requests.Session | None = None) -> LinkReport:
    """Open-access copies of a work, best first: direct PDFs, then landing pages."""
    http = session or requests.Session()
    report = LinkReport()
    pdfs: list[Link] = []
    pages: list[Link] = []

    def add(url: str | None, kind: str, origin: str, license: str | None) -> None:
        if url and all(l.url != url for l in pdfs + pages):
            (pdfs if kind == "pdf" else pages).append(Link(url, kind, origin, license))

    if openalex_id:
        params = {"select": "open_access,best_oa_location,locations"}
        if openalex_key:
            params["api_key"] = openalex_key
        try:
            resp = http.get(OPENALEX_WORK.format(id=openalex_id), params=params, timeout=TIMEOUT,
                            headers={"User-Agent": USER_AGENT})
            work = resp.json() if resp.status_code == 200 else None
        except (requests.RequestException, ValueError):
            work = None
        if work is None:
            report.notes.append("OpenAlex could not be reached.")
        else:
            report.is_open_access = bool((work.get("open_access") or {}).get("is_oa"))
            locations = [work.get("best_oa_location") or {}] + list(work.get("locations") or [])
            for loc in locations:
                if not loc or not loc.get("is_oa"):
                    continue
                name = ((loc.get("source") or {}).get("display_name") or "open-access copy")[:80]
                add(loc.get("pdf_url"), "pdf", f"OpenAlex: {name}", loc.get("license"))
                add(_arxiv_pdf(loc.get("landing_page_url")), "pdf", "arXiv", loc.get("license"))
                add(loc.get("landing_page_url"), "page", f"OpenAlex: {name}", loc.get("license"))
            add((work.get("open_access") or {}).get("oa_url"), "page", "OpenAlex", None)

    if doi and unpaywall_email:
        try:
            resp = http.get(UNPAYWALL.format(doi=doi), params={"email": unpaywall_email}, timeout=TIMEOUT,
                            headers={"User-Agent": USER_AGENT})
            data = resp.json() if resp.status_code == 200 else None
        except (requests.RequestException, ValueError):
            data = None
        if data:
            report.is_open_access = report.is_open_access or bool(data.get("is_oa"))
            for loc in [data.get("best_oa_location") or {}] + list(data.get("oa_locations") or []):
                add(loc.get("url_for_pdf"), "pdf", "Unpaywall", loc.get("license"))
                add(loc.get("url_for_landing_page"), "page", "Unpaywall", loc.get("license"))
    report.links = pdfs + pages
    return report


_META = re.compile(r"<meta\s+[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r'(\w[\w:-]*)\s*=\s*("([^"]*)"|\'([^\']*)\'|([^\s>]+))')


def pdf_link_in_html(html: str, base_url: str) -> str | None:
    """The PDF a journal page points to (``<meta name="citation_pdf_url">``), if any."""
    for tag in _META.findall(html[:500_000]):
        attrs = {m.group(1).lower(): unescape(m.group(3) or m.group(4) or m.group(5) or "") for m in _ATTR.finditer(tag)}
        if attrs.get("name", "").lower() == "citation_pdf_url" and attrs.get("content"):
            return urljoin(base_url, attrs["content"].strip())
    return None
