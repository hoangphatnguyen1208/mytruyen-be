"""Read bounded text from public web pages for the search harness."""

import asyncio
import ipaddress
import re
import socket
from html.parser import HTMLParser

import httpx


MAX_BYTES = 512 * 1024
MAX_CHARS = 6000
MAX_REDIRECTS = 3
FETCH_TIMEOUT = 5

_PRIVATE_SUFFIXES = (".localhost", ".local", ".lan", ".internal", ".home", ".onion", ".invalid", ".test")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_IPV6_UNICAST = ipaddress.IPv6Network("2000::/3")
_IPV6_TRANSITION = (ipaddress.IPv6Network("2001::/32"), ipaddress.IPv6Network("2002::/16"))


def _is_public_address(address):
    if not address.is_global or address.is_multicast or address.is_reserved:
        return False
    if address.version == 6:
        return address in _IPV6_UNICAST and all(address not in network for network in _IPV6_TRANSITION)
    return True


def _checked_url(value):
    if len(value) > 4096 or any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
        raise ValueError("Invalid URL")
    authority = re.split(r"[/#?]", value.partition("://")[2], maxsplit=1)[0]
    url = httpx.URL(value)
    if url.scheme not in {"http", "https"} or not url.host or "@" in authority or url.port is not None:
        raise ValueError("Expected a plain HTTP(S) public URL on a default port")
    host = url.raw_host.decode("ascii").rstrip(".")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or host.endswith(_PRIVATE_SUFFIXES):
            raise ValueError("Expected a public host") from None
        if not all(_HOST_LABEL.fullmatch(label) for label in host.split(".")):
            raise ValueError("Invalid DNS host") from None
        # Reject alternate IPv4 spellings understood by platform resolvers.
        try:
            socket.inet_aton(host)
        except OSError:
            pass
        else:
            raise ValueError("Noncanonical IPv4 host") from None
    else:
        if not _is_public_address(address):
            raise ValueError("Nonpublic IP address")
    return url.copy_with(host=host, fragment=None)


def is_public_url(url: str) -> bool:
    """Check URL syntax without resolving its hostname."""
    try:
        _checked_url(url)
    except (ValueError, httpx.InvalidURL):
        return False
    return True


async def _resolve_public_address(url: httpx.URL) -> str:
    host = url.raw_host.decode("ascii")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        port = 443 if url.scheme == "https" else 80
        records = await asyncio.get_running_loop().getaddrinfo(
            host + ".", port, type=socket.SOCK_STREAM
        )
        addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses or any(not _is_public_address(address) for address in addresses):
        raise ValueError("DNS returned a nonpublic address")
    # IPv4 is more likely to have an egress route in container deployments.
    return str(min(addresses, key=lambda address: address.version))


class _PageText(HTMLParser):
    _SKIP = {"script", "style", "template", "noscript", "svg", "nav", "footer", "aside", "form",
             "iframe", "object", "canvas", "select", "button"}
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
             "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.skipped_tag = ""
        self.skipped_depth = 0
        self.primary = []
        self.title = []
        self.all_text = []
        self.primary_text = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._VOID:
            return
        if self.skipped_depth:
            self.skipped_depth += tag == self.skipped_tag
            return
        attrs = dict(attrs)
        hidden = "hidden" in attrs or attrs.get("aria-hidden") == "true"
        if tag in self._SKIP or hidden:
            self.skipped_tag = tag
            self.skipped_depth = 1
        elif tag in {"main", "article"}:
            self.primary.append(tag)
        elif tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if self.skipped_depth:
            self.skipped_depth -= tag == self.skipped_tag
        elif self.primary and tag == self.primary[-1]:
            self.primary.pop()
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        text = data.strip()
        if self.skipped_depth or not text:
            return
        if self.in_title:
            self.title.append(text)
        else:
            self.all_text.append(text)
            if self.primary:
                self.primary_text.append(text)

    def readable_text(self):
        title = " ".join(self.title)[:240]
        primary = " ".join(self.primary_text)
        body = primary if len(primary) >= 120 else " ".join(self.all_text)
        return f"{title} {body}" if body else ""


def _read_html(content):
    parser = _PageText()
    parser.feed(content)
    parser.close()
    return parser.readable_text()


async def _fetch_content(url):
    for _ in range(MAX_REDIRECTS + 1):
        address = await _resolve_public_address(url)
        pinned = url.copy_with(host=address)
        # A separate connection per hop keeps TLS identity tied to this hostname.
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
            async with client.stream(
                "GET",
                pinned,
                headers={
                    "Host": url.netloc.decode("ascii"),
                    "Accept": "text/html, application/xhtml+xml, text/plain",
                    "Accept-Encoding": "identity",
                    "User-Agent": "MyTruyenSearch/1.0",
                },
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            ) as response:
                if response.is_redirect and "location" in response.headers:
                    target = _checked_url(str(url.join(response.headers["location"])))
                    if target.raw_host.removeprefix(b"www.") != url.raw_host.removeprefix(b"www."):
                        return "", ""
                    if url.scheme == "https" and target.scheme != "https":
                        return "", ""
                    url = target
                    continue
                response.raise_for_status()
                media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
                    return "", media_type
                if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
                    return "", media_type
                data = bytearray()
                async for chunk in response.aiter_raw(chunk_size=16384):
                    data.extend(chunk[: MAX_BYTES - len(data)])
                    if len(data) >= MAX_BYTES:
                        break
                return data.decode(response.encoding or "utf-8", errors="replace"), media_type
    return "", ""


async def fetch_page(url: str) -> str:
    """Return readable page text or an empty string if retrieval fails."""
    try:
        async with asyncio.timeout(FETCH_TIMEOUT):
            content, media_type = await _fetch_content(_checked_url(url))
            if content and media_type != "text/plain":
                content = await asyncio.to_thread(_read_html, content)
            return " ".join(content.split())[:MAX_CHARS]
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, LookupError, AssertionError):
        return ""
