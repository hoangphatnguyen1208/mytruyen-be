"""Find catalog stories by the titles an AI answer names."""
import re
import unicodedata

from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Author, Book

MAX_TITLES = 3
MAX_STORIES = 4


class StoryMatch(BaseModel):
    name: str
    slug: str
    author: str | None
    poster: dict
    chapter_count: int
    exact: bool  # False when the catalog title only starts with the title searched for


def _normalized(title: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFC", title).casefold()))


async def match_stories(session: AsyncSession, titles: list[str]) -> list[StoryMatch]:
    """Published stories for these titles: same title first, then titles that extend it."""
    matches: dict[str, StoryMatch] = {}
    for title in titles[:MAX_TITLES]:
        title = unicodedata.normalize("NFC", title).strip(" \"'“”.,:;!?")
        wanted = _normalized(title)
        if not wanted:
            continue
        rows = await session.exec(
            select(Book.name, Book.slug, Author.name, Book.poster, Book.chapter_count)
            .join(Author, Author.id == Book.author_id, isouter=True)
            .where(Book.published, func.lower(Book.name).startswith(func.lower(title)))
            .order_by(func.length(Book.name), Book.id)
            .limit(10)
        )
        for name, slug, author, poster, chapter_count in rows:
            found = _normalized(name)
            exact = found == wanted
            # One-word titles would pull in unrelated stories, so they need the same title.
            if exact or (" " in wanted and found.startswith(wanted + " ")):
                match = StoryMatch(name=name, slug=slug, author=author, poster=poster or {},
                                   chapter_count=chapter_count, exact=exact)
                if exact or slug not in matches:
                    matches[slug] = match
    return sorted(matches.values(), key=lambda match: not match.exact)[:MAX_STORIES]
