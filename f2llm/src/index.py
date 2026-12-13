"""In-memory hybrid search: title matches, then near-miss titles, then meaning."""
import re
import unicodedata
import zlib
from dataclasses import dataclass

import numpy as np

DIMENSIONS = 320
SIGNATURE_BYTES = 256
MAX_TITLE_MATCHES = 50
MAX_NEAR_MISSES = 5
MAX_CANDIDATES = 60
# A title counts as misspelled when it is at most one wrong letter in this many away.
LETTERS_PER_TYPO = 7


def words_of(text: str) -> str:
    """Lowercase words with their accents."""
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold()))


def plain_of(text: str) -> str:
    """Lowercase words without accents."""
    folded = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in folded if not unicodedata.combining(c))))


def trigrams(plain: str, open_ended: bool = False) -> set[str]:
    """Groups of three letters per word. Open ended leaves out the end of the last word."""
    groups = [f"  {word} " for word in plain.split()]
    if open_ended and groups:
        groups[-1] = groups[-1][:-1]
    return {group[i:i + 3] for group in groups for i in range(len(group) - 2)}


def signature(groups: set[str]) -> np.ndarray:
    """A bitmap of the groups. Collisions only let in candidates that are checked later."""
    bits = np.zeros(SIGNATURE_BYTES, np.uint8)
    for group in groups:
        slot = zlib.crc32(group.encode()) % (SIGNATURE_BYTES * 8)
        bits[slot >> 3] |= 1 << (slot & 7)
    return bits.view(np.uint64)


def closeness(title: str, wanted: str) -> int | None:
    """0 for the same title, higher for looser matches, None when it isn't in the title."""
    if title == wanted:
        return 0
    if title.startswith(wanted + " "):
        return 1
    if f" {wanted} " in f" {title} ":
        return 2
    if title.startswith(wanted):
        return 3
    return 4 if f" {wanted}" in title else None


def typos(title: str, query: str, limit: int) -> int | None:
    """Fewest edits that turn the query into consecutive words of the title, if within the limit.

    An edit adds, drops or replaces a letter, or swaps two neighbours.
    """
    size = len(title)
    starts = [0 if i == 0 or title[i - 1:i] == " " else limit + 1 for i in range(size + 1)]
    before, current = None, starts
    for i, letter in enumerate(query, 1):
        row = [i]
        for j in range(1, size + 1):
            cost = min(current[j - 1] + (title[j - 1] != letter), current[j] + 1, row[j - 1] + 1)
            if before and j > 1 and letter == title[j - 2] and query[i - 2] == title[j - 1]:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > limit:
            return None
        before, current = current, row
    fewest = min(current[j] for j in range(size + 1) if j == size or title[j] == " ")
    return fewest if fewest <= limit else None


@dataclass(frozen=True, slots=True)
class Title:
    words: str
    plain: str
    slug: str  # can predate a change of title, so readers may still know the book by it

    @classmethod
    def of(cls, name: str, slug: str):
        return cls(words_of(name), plain_of(name), plain_of(slug))


class SearchIndex:
    """Published books. Not thread-safe: use it from the event loop only."""

    def __init__(self):
        self.rows: dict[int, int] = {}
        self.titles: list[Title] = []
        self.ids = np.zeros(1024, np.int64)
        self.vectors = np.zeros((1024, DIMENSIONS), np.float32)
        self.embedded = np.zeros(1024, bool)
        self.signatures = np.zeros((1024, SIGNATURE_BYTES // 8), np.uint64)

    def __len__(self):
        return len(self.titles)

    def put(self, book_id: int, name: str, slug: str, vector: np.ndarray | None):
        row = self.rows.get(book_id)
        if row is None:
            row = len(self.titles)
            if row == len(self.ids):
                for field in ("ids", "vectors", "embedded", "signatures"):
                    old = getattr(self, field)
                    grown = np.zeros((row + row // 4, *old.shape[1:]), old.dtype)
                    grown[:row] = old
                    setattr(self, field, grown)
            self.rows[book_id] = row
            self.titles.append(None)
        title = Title.of(name, slug)
        self.titles[row] = title
        self.ids[row] = book_id
        self.embedded[row] = vector is not None
        self.vectors[row] = 0 if vector is None else vector
        self.signatures[row] = signature(trigrams(title.plain) | trigrams(title.slug))

    def remove(self, book_id: int):
        row = self.rows.pop(book_id, None)
        if row is None:
            return
        last = len(self.titles) - 1
        if row != last:
            for field in (self.ids, self.vectors, self.embedded, self.signatures):
                field[row] = field[last]
            self.titles[row] = self.titles[last]
            self.rows[int(self.ids[row])] = row
        self.titles.pop()

    def by_title(self, query: str) -> list[int]:
        """Books with the query in their title, closest first. The last word may be incomplete."""
        words, plain = words_of(query), plain_of(query)
        if not plain:
            return []
        accented = words != plain
        wanted = signature(trigrams(plain, open_ended=True))
        candidates = np.flatnonzero(((self.signatures[:len(self)] & wanted) == wanted).all(axis=1))
        ranked = []
        for row in candidates:
            title = self.titles[row]
            match, missing_accents = closeness(title.words, words), False
            if match is None or not accented:
                matches = [m for m in (closeness(title.plain, plain), closeness(title.slug, plain)) if m is not None]
                if not matches:
                    continue
                match, missing_accents = min(matches), accented
            ranked.append((missing_accents, match, len(title.words), int(self.ids[row])))
        ranked.sort()
        if ranked and not ranked[0][0]:
            # Other accents are a fallback: tiền is not tiên, and "sủng mị" is not "súng miền".
            ranked = [r for r in ranked if not r[0] or (" " in words and r[1] < 3)]
        return [book_id for *_, book_id in ranked[:MAX_TITLE_MATCHES]]

    def by_near_miss(self, query: str) -> list[int]:
        """Books whose title contains a slightly misspelled query."""
        plain = plain_of(query)
        limit = len(plain) // LETTERS_PER_TYPO
        if not limit or not len(self):
            return []
        wanted = signature(trigrams(plain))
        shared = np.bitwise_count(self.signatures[:len(self)] & wanted).sum(axis=1)
        # One wrong letter spoils up to four groups.
        enough = max(int(np.bitwise_count(wanted).sum()) - 4 * limit, 2)
        candidates = np.flatnonzero(shared >= enough)
        candidates = candidates[np.argsort(-shared[candidates].astype(int), kind="stable")[:MAX_CANDIDATES]]
        ranked = []
        for row in candidates:
            title = self.titles[row].plain
            edits = typos(title, plain, limit)
            if edits is not None:
                ranked.append((edits, len(title), int(self.ids[row])))
        return [book_id for *_, book_id in sorted(ranked)[:MAX_NEAR_MISSES]]

    def leading(self, query: str) -> list[int]:
        """Books to show before the ranking by meaning."""
        return self.by_title(query) or self.by_near_miss(query)

    def page(self, leading: list[int], vector: np.ndarray | None, offset: int, limit: int) -> dict:
        """One page of the leading books followed by the rest. No vector is needed within the leading books."""
        leading = [book_id for book_id in leading if book_id in self.rows]
        size = len(self)
        rest = self.embedded[:size].copy()
        rest[[self.rows[book_id] for book_id in leading]] = False
        ids = leading[offset:offset + limit]
        start = max(offset - len(leading), 0)
        wanted = min(limit - len(ids), int(rest.sum()) - start)
        if wanted > 0 and vector is not None:
            scores = np.where(rest, self.vectors[:size] @ vector, -np.inf)
            order = np.lexsort((self.ids[:size], -scores))
            ids = ids + self.ids[:size][order[start:start + wanted]].tolist()
        return {"ids": ids, "total": len(leading) + int(rest.sum())}
