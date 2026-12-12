"""Retrieve and rank public story sources from the private SearXNG service."""

import asyncio
from dataclasses import dataclass
from html import unescape
import re
import unicodedata

import httpx
from pydantic import ValidationError

from .contract import Source
from .fetch import fetch_page, is_public_url


MAX_CANDIDATES = 30
MAX_RESULTS = 5
MAX_FETCHES = 3
MAX_EXCERPT = 900

_STORY_TERMS = {
    "truyen", "tieuthuyet", "truyentranh", "manga", "manhua", "manhwa",
    "webtoon", "novel", "story", "synopsis", "chapter",
}
_STORY_PHRASES = ("tieu thuyet", "chuong moi", "chuong truyen", "nhan vat")
_VENUE_PHRASES = ("dat ban", "chi duong", "giao do an", "google maps", "thuc don")
_QUERY_STOPWORDS = _STORY_TERMS | {
    "cho", "cua", "cac", "doc", "hay", "mot", "nhung", "the", "tim", "tranh", "voi",
}
_MEDIA_DOMAINS = {"facebook.com", "instagram.com", "tiktok.com", "youtube.com", "youtu.be",
                  "bilibili.tv", "bilibili.com"}
_TRACKING_PARAMS = {"fbclid", "gclid", "msclkid"}
_TAG = re.compile(r"<[^>]*>")
_WORD = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class Candidate:
    title: str
    url: str
    host: str
    snippet: str
    score: int


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    return _WORD.findall("".join(char for char in folded if not unicodedata.combining(char)))


def _has_phrase(words: list[str], phrases: tuple[str, ...]) -> bool:
    text = f" {' '.join(words)} "
    return any(f" {phrase} " in text for phrase in phrases)


def _clean(text: str, limit: int) -> str:
    return " ".join(unescape(_TAG.sub("", text[:6000])).split())[:limit]


def _candidate(row: object, query_terms: set[str]) -> Candidate | None:
    if not isinstance(row, dict):
        return None
    title, raw_url, snippet = (row.get(key) for key in ("title", "url", "content"))
    if not isinstance(title, str) or not isinstance(raw_url, str) or not is_public_url(raw_url):
        return None
    title = _clean(title, 240)
    if not title:
        return None
    snippet = _clean(snippet, MAX_EXCERPT) if isinstance(snippet, str) else ""
    url = httpx.URL(raw_url).copy_with(fragment=None)
    host = url.host.rstrip(".").removeprefix("www.")
    if any(host == domain or host.endswith("." + domain) for domain in _MEDIA_DOMAINS):
        return None
    if {"video", "videos", "shorts", "reels"}.intersection(url.path.lower().split("/")):
        return None
    for key in url.params:
        if key.lower().startswith("utm_") or key.lower() in _TRACKING_PARAMS:
            url = url.copy_remove_param(key)
    try:
        source = Source(title=title, url=str(url))
    except ValidationError:
        return None

    title_words = _words(title)
    snippet_words = _words(snippet)
    address_words = _words(host + "/" + url.path)
    story_words = title_words + snippet_words + address_words
    story_signals = (bool(set(story_words) & _STORY_TERMS)
                     or _has_phrase(story_words, _STORY_PHRASES)
                     or any(key in host for key in ("novel", "truyen", "manga")))
    title_matches = len(query_terms.intersection(title_words))
    if not story_signals and (
        title_matches < 2
        or _has_phrase(snippet_words + title_words, _VENUE_PHRASES)
    ):
        return None

    score = 4 * title_matches + len(query_terms.intersection(snippet_words)) + 3 * story_signals
    return Candidate(title, str(source.url), host, snippet, score)


def _rank(rows: list, query_terms: set[str], seen: set[str]) -> list[Candidate]:
    # For duplicate hits, prefer the copy with stronger text and keep engine order on ties.
    candidates = {}
    for row in rows[:MAX_CANDIDATES]:
        candidate = _candidate(row, query_terms)
        if candidate and candidate.url not in seen:
            previous = candidates.get(candidate.url)
            if previous is None or candidate.score > previous.score or not previous.snippet:
                candidates[candidate.url] = candidate

    ranked = sorted(candidates.values(), key=lambda item: item.score, reverse=True)
    if not ranked:
        return []
    # A review can omit parts of a long title while matching the same plot.
    score_floor = ranked[0].score / 2
    distinct, repeated = [], []
    hosts = set()
    for candidate in ranked:
        if candidate.score < score_floor:
            break
        if candidate.host in hosts:
            repeated.append(candidate)
        else:
            distinct.append(candidate)
            hosts.add(candidate.host)
    return (distinct + repeated)[:MAX_RESULTS]


def _page_excerpt(content: str, candidate: Candidate, query_terms: set[str]) -> str:
    # Score overlapping windows so navigation or an unrelated opening doesn't bury evidence.
    title_terms = set(_words(candidate.title)) - _QUERY_STOPWORDS
    best_score = 0
    best = ""
    for start in range(0, len(content), 600):
        window = content[start:start + MAX_EXCERPT]
        if start and not content[start - 1].isspace():
            window = window.partition(" ")[2]
        terms = set(_words(window))
        overlap = 3 * len(query_terms & terms) + len(title_terms & terms)
        if overlap > best_score:
            best_score = overlap
            best = window.strip()
    return best


async def retrieve(
    client: httpx.AsyncClient, searxng_url: str, query: str, seen: set[str]
) -> list[dict]:
    response = await client.get(
        searxng_url.rstrip("/") + "/search",
        params={"q": query, "format": "json", "language": "vi", "categories": "general"},
    )
    response.raise_for_status()
    payload = response.json()
    rows = payload["results"]
    if not isinstance(rows, list):
        raise ValueError("Unexpected SearXNG search results")
    if not rows and payload.get("unresponsive_engines"):
        raise httpx.RequestError("Search engines unavailable")

    query_terms = set(_words(query)) - _QUERY_STOPWORDS
    ranked = _rank(rows, query_terms, seen)
    pages = await asyncio.gather(*(fetch_page(candidate.url) for candidate in ranked[:MAX_FETCHES]))
    results = []
    for index, candidate in enumerate(ranked):
        page = _page_excerpt(pages[index], candidate, query_terms) if index < len(pages) else ""
        if page or candidate.snippet:
            results.append({
                "title": candidate.title,
                "url": candidate.url,
                "excerpt": page or candidate.snippet,
                "kind": "page" if page else "snippet",
            })
    return results
