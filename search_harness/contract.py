from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: Text


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Text
    mode: Literal["overview", "research"] = "overview"
    history: list[Turn] = Field(default_factory=list, max_length=8)


class Source(BaseModel):
    title: str
    url: HttpUrl


class Claim(BaseModel):
    text: str
    sources: list[Source] = Field(min_length=1)


class SearchResult(BaseModel):
    status: Literal["answered", "partial", "insufficient", "off_topic"]
    claims: list[Claim] = Field(default_factory=list)
    # Works named in the claims above, for matching against the catalog.
    titles: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    searches: int = 0
