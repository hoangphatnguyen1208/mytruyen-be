import asyncio
import socket

import httpx
import pytest

from search_harness import fetch

_ASYNC_CLIENT = httpx.AsyncClient


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://10.0.0.1/", "http://169.254.169.254/latest/meta-data/",
    "http://[::1]/", "http://localhost/", "http://service.internal/",
    "file:///etc/passwd", "https://user:pass@example.com/", "https://example.com:8443/",
    "https://127.1/", "https://example.com\\@127.0.0.1/",
])
def test_rejects_nonpublic_or_ambiguous_url_syntax(url):
    assert not fetch.is_public_url(url)


@pytest.mark.parametrize("url", [
    "https://example.com/story", "http://books.example.org/chapter/1?q=2",
    "https://[2606:4700:4700::1111]/story",
])
def test_accepts_public_http_urls(url):
    assert fetch.is_public_url(url)


async def test_rejects_dns_resolution_that_includes_private_address(monkeypatch):
    async def resolve(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in ("93.184.216.34", "10.1.2.3")]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(ValueError, match="nonpublic"):
        await fetch._resolve_public_address(httpx.URL("https://example.com/story"))


async def test_fetch_extracts_article_text_and_discards_navigation_and_scripts(monkeypatch):
    async def resolve(_url):
        return "93.184.216.34"

    async def handler(request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "example.com"
        assert request.extensions["sni_hostname"] == "example.com"
        html = """<html><head><title>Story title</title><script>ignore secret</script></head>
        <body><nav>navigation text</nav><main><h1>Story</h1><p>Verified story details with
        a sufficiently long passage for the extraction preference.</p></main><footer>footer text</footer>
        <div hidden>hidden text</div></body></html>"""
        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield html.encode()

        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, stream=Body())

    monkeypatch.setattr(fetch, "_resolve_public_address", resolve)
    monkeypatch.setattr(fetch.httpx, "AsyncClient", lambda **_kwargs: _ASYNC_CLIENT(
        transport=httpx.MockTransport(handler), trust_env=False
    ))

    result = await fetch.fetch_page("https://example.com/story#chapter")

    assert result.startswith("Story title")
    assert "Verified story details" in result
    assert all(text not in result for text in ("navigation", "footer", "secret", "hidden"))


async def test_rejects_redirect_to_private_address(monkeypatch):
    async def resolve(url):
        assert url.host == "example.com"
        return "93.184.216.34"

    async def handler(_request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})

    monkeypatch.setattr(fetch, "_resolve_public_address", resolve)
    monkeypatch.setattr(fetch.httpx, "AsyncClient", lambda **_kwargs: _ASYNC_CLIENT(
        transport=httpx.MockTransport(handler), trust_env=False
    ))

    assert await fetch.fetch_page("https://example.com/story") == ""
