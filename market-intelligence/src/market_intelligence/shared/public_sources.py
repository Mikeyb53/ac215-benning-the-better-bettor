"""Bounded public-URL retrieval and document text extraction."""

from __future__ import annotations

import ipaddress
import json
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from xml.etree import ElementTree
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3 import PoolManager

MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 2_000_000
REQUEST_TIMEOUT = (4, 12)
SENSITIVE_QUERY_KEYS = {
    "access_token",
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "key",
    "password",
    "secret",
    "session",
    "signature",
    "token",
}
TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}


class PublicSourceError(ValueError):
    """A submitted URL or response is outside the public fetch policy."""


class RetryableSourceError(PublicSourceError):
    """A temporary DNS or network failure while retrieving a public source."""


@dataclass(frozen=True, slots=True)
class PublicArticle:
    final_url: str
    title: str | None
    text: str
    content_type: str


def _json_ld_text(blocks: list[str]) -> tuple[str | None, list[str]]:
    headline: str | None = None
    parts: list[str] = []

    def walk(node: object) -> None:
        nonlocal headline
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            headline = headline or (node.get("headline") or None)
            for key in ("articleBody", "description"):
                value = node.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value)
            walk(node.get("@graph"))

    for block in blocks:
        try:
            walk(json.loads(block))
        except ValueError:
            continue
    return headline if isinstance(headline, str) else None, parts


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._title_depth = 0
        self._in_title = False
        self.text_parts: list[str] = []
        self.title_parts: list[str] = []
        self.meta_descriptions: list[str] = []
        self.json_ld: list[str] = []
        self._in_json_ld = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        if tag == "meta" and values.get("content"):
            name = (values.get("name") or values.get("property") or "").lower()
            if name in {"description", "og:description", "twitter:description"}:
                self.meta_descriptions.append(values["content"])
        if tag == "script" and "ld+json" in values.get("type", "").lower():
            self._in_json_ld = True
            self.json_ld.append("")
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
            self._title_depth += 1
        elif tag in {"p", "br", "div", "li", "h1", "h2", "h3", "article"}:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_json_ld = False
        if tag in {"script", "style", "noscript", "svg"} and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title" and self._title_depth:
            self._title_depth -= 1
            self._in_title = self._title_depth > 0
        elif tag in {"p", "div", "li", "h1", "h2", "h3", "article"}:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_json_ld and self.json_ld:
            self.json_ld[-1] += data
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        self.text_parts.append(data)


def canonicalize_public_url(value: str) -> str:
    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
    except ValueError as error:
        raise PublicSourceError("The submitted URL is malformed.") from error

    if parsed.scheme.lower() != "https":
        raise PublicSourceError("Only HTTPS public pages are supported.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise PublicSourceError("The URL must have a hostname and no embedded credentials.")
    if port not in (None, 443):
        raise PublicSourceError("Only the standard HTTPS port is supported.")

    hostname = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    if not hostname or hostname == "localhost" or hostname.endswith(".localhost"):
        raise PublicSourceError("Local hostnames are not permitted.")

    query_items = parse_qsl(parsed.query, keep_blank_values=True)
    if any(key.lower() in SENSITIVE_QUERY_KEYS for key, _ in query_items):
        raise PublicSourceError("URLs containing credential-like query parameters are not accepted.")
    safe_query = [
        (key, item)
        for key, item in query_items
        if key.lower() not in TRACKING_QUERY_KEYS
        and not key.lower().startswith(TRACKING_QUERY_PREFIXES)
    ]
    return urlunsplit(
        ("https", hostname, parsed.path or "/", urlencode(safe_query), "")
    )


def resolve_public_addresses(hostname: str) -> list[str]:
    try:
        records = socket.getaddrinfo(
            hostname, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except OSError as error:
        raise RetryableSourceError(
            "The source hostname could not be resolved."
        ) from error
    addresses = list(dict.fromkeys(record[4][0] for record in records))
    if not addresses:
        raise RetryableSourceError(
            "The source hostname has no network addresses."
        )
    for address in addresses:
        try:
            parsed = ipaddress.ip_address(address.split("%", 1)[0])
        except ValueError as error:
            raise PublicSourceError("The source hostname resolved to an invalid address.") from error
        if not parsed.is_global:
            raise PublicSourceError("The source hostname resolved to a non-public address.")
    return addresses


class _PinnedHTTPSAdapter(HTTPAdapter):
    def __init__(self, hostname: str) -> None:
        self.hostname = hostname
        super().__init__(max_retries=0)

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **kwargs):
        kwargs["assert_hostname"] = self.hostname
        kwargs["server_hostname"] = self.hostname
        self.poolmanager = PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **kwargs,
        )


FEED_CONTENT_TYPES = frozenset(
    {
        "application/rss+xml",
        "application/atom+xml",
        "application/xml",
        "text/xml",
    }
)


def _fetch_public(
    value: str, accept: str, allowed_types: frozenset[str] | set[str]
) -> tuple[str, str, str, int]:
    """Fetch a public HTTPS resource with SSRF pinning; return (text, type, url, size)."""
    current_url = canonicalize_public_url(value)

    for redirect_count in range(MAX_REDIRECTS + 1):
        parsed = urlsplit(current_url)
        hostname = parsed.hostname
        if hostname is None:
            raise PublicSourceError("The source URL must include a hostname.")
        addresses = resolve_public_addresses(hostname)
        address = addresses[0]
        ip = ipaddress.ip_address(address)
        host_for_url = f"[{address}]" if ip.version == 6 else address
        request_url = urlunsplit(
            ("https", host_for_url, parsed.path or "/", parsed.query, "")
        )

        session = requests.Session()
        session.trust_env = False
        session.mount("https://", _PinnedHTTPSAdapter(hostname))
        response = None
        try:
            response = session.get(
                request_url,
                headers={
                    "Host": hostname,
                    "User-Agent": "BetterBettorMarketIntel/0.1",
                    "Accept": accept,
                },
                allow_redirects=False,
                stream=True,
                timeout=REQUEST_TIMEOUT,
            )
            if response.is_redirect or response.is_permanent_redirect:
                location = response.headers.get("Location")
                if not location or redirect_count == MAX_REDIRECTS:
                    raise PublicSourceError("The source redirected too many times.")
                current_url = canonicalize_public_url(urljoin(current_url, location))
                continue

            if response.status_code == 429 or response.status_code >= 500:
                raise RetryableSourceError(
                    f"The source temporarily returned HTTP status {response.status_code}."
                )
            if not response.ok:
                raise PublicSourceError(
                    f"The source returned HTTP status {response.status_code}."
                )
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            if content_type not in allowed_types:
                raise PublicSourceError(
                    f"Unsupported content type {content_type or 'unknown'}."
                )
            body = bytearray()
            for chunk in response.iter_content(chunk_size=16_384):
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise PublicSourceError("The source page exceeds the response size limit.")
            encoding = response.encoding or "utf-8"
            decoded = bytes(body).decode(encoding, errors="replace")
            response_url = current_url
        except requests.RequestException as error:
            raise RetryableSourceError(
                "The public source request failed."
            ) from error
        finally:
            if response is not None:
                response.close()
            session.close()
        return decoded, content_type, response_url, len(body)

    raise PublicSourceError("The source redirected too many times.")


@dataclass(frozen=True, slots=True)
class FeedItem:
    link: str
    title: str
    text: str


_CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}encoded"
_ATOM_NS = "{http://www.w3.org/2005/Atom}"


def _html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    return " ".join(" ".join(parser.text_parts).split())


def parse_feed(xml_text: str) -> list[FeedItem]:
    """Parse RSS 2.0 or Atom into items, preferring full content over summaries."""
    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise PublicSourceError("The feed contains a disallowed XML declaration.")
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as error:
        raise PublicSourceError("The source is not a valid RSS or Atom feed.") from error

    items: list[FeedItem] = []
    for node in root.iter():
        if node.tag not in ("item", f"{_ATOM_NS}entry"):
            continue
        is_atom = node.tag != "item"
        title = (node.findtext(f"{_ATOM_NS}title" if is_atom else "title") or "").strip()
        if is_atom:
            link_node = node.find(f"{_ATOM_NS}link")
            link = (link_node.get("href") if link_node is not None else "") or ""
            candidates = [
                node.findtext(f"{_ATOM_NS}content"),
                node.findtext(f"{_ATOM_NS}summary"),
            ]
        else:
            link = (node.findtext("link") or node.findtext("guid") or "").strip()
            candidates = [node.findtext(_CONTENT_NS), node.findtext("description")]
        body = next((_html_to_text(c) for c in candidates if c and c.strip()), "")
        if link and body:
            items.append(FeedItem(link=link.strip(), title=title, text=body))
    return items


def fetch_public_feed(value: str) -> list[FeedItem]:
    """Fetch a public RSS/Atom feed with the same SSRF protections as articles."""
    decoded, _, _, _ = _fetch_public(
        value, "application/rss+xml,application/atom+xml,application/xml,text/xml",
        FEED_CONTENT_TYPES,
    )
    return parse_feed(decoded)


def fetch_public_article(value: str) -> PublicArticle:
    """Fetch a public HTTPS page with redirect validation and bounded response size."""
    decoded, content_type, response_url, size = _fetch_public(
        value, "text/html,text/plain", {"text/html", "text/plain"}
    )
    if content_type == "text/html":
        parser = _TextExtractor()
        parser.feed(decoded)
        title = " ".join(" ".join(parser.title_parts).split()) or None
        text = " ".join(" ".join(parser.text_parts).split())
        headline, structured = _json_ld_text(parser.json_ld)
        title = title or headline
        if len(text) < 200:
            extras = [
                part
                for part in structured + parser.meta_descriptions
                if part.strip() and part.strip() not in text
            ]
            text = " ".join(" ".join([text, *extras]).split())
    else:
        title = None
        text = decoded.strip()
    if not text:
        raise PublicSourceError(
            "The source page contains no extractable text "
            f" (content-type {content_type}, {size} bytes received). "
            "The site may block automated requests; paste the text instead."
        )
    return PublicArticle(
        final_url=response_url,
        title=title,
        text=text,
        content_type=content_type,
    )
