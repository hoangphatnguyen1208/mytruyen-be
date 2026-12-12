import httpx

from search_harness import retrieval


async def test_rank_story_pages_deduplicate_and_use_snippets_when_page_unavailable(monkeypatch):
    primary = "https://novel.example.org/book"
    secondary = "https://books.example.com/review"
    rows = [
        {"title": "Quán ăn sáng 2 giờ chiều", "url": "https://example.org/menu",
         "content": "Thực đơn và chỉ đường"},
        {"title": "Review truyện quán ăn sáng", "url": secondary,
         "content": "Phạm Lý mở quán ăn sáng lúc hai giờ chiều."},
        {"title": "Truyện quán ăn sáng 2 giờ chiều", "url": primary + "?utm_source=test#about",
         "content": "Giới thiệu truyện"},
        {"title": "Truyện quán ăn sáng 2 giờ chiều", "url": primary, "content": ""},
    ]
    fetched = []

    async def fetch(url):
        fetched.append(url)
        if url == primary:
            return "Mục lục " * 200 + "Phạm Lý mở quán ăn sáng vào 2 giờ chiều."
        return ""

    monkeypatch.setattr(retrieval, "fetch_page", fetch)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"results": rows}))
    async with httpx.AsyncClient(transport=transport) as client:
        query = "quan an sang 2 gio chieu truyen"
        results = await retrieval.retrieve(client, "http://searxng", query, set())
        assert [row["url"] for row in results] == [primary, secondary]
        assert results[0]["kind"] == "page" and "Phạm Lý" in results[0]["excerpt"]
        assert results[1]["kind"] == "snippet" and results[1]["excerpt"] == rows[1]["content"]
        assert not await retrieval.retrieve(client, "http://searxng", query, {primary, secondary})
    assert sorted(fetched) == sorted([primary, secondary])
