"""Verify pagination and the existing frontend contract against a running API."""
import json
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

base = sys.argv[1].rstrip("/") + "/api/v1/"
def get(route, **params):
    url = base + route + "?" + urlencode(params)
    start = time.perf_counter()
    with urlopen(Request(url, headers={"User-Agent":"Mytruyen-Deployment-Check/1.0"}),timeout=20) as response:
        data = json.load(response)
        if route.startswith("search/"):
            assert response.headers.get("X-Search-Backend") == "pgvector"
            assert response.headers.get("X-Search-Model") == "F2LLM-v2-80M-INT8"
    assert data["success"]
    print(route, round(1000*(time.perf_counter()-start)), "ms", flush=True)
    return data

term = "Thiếu niên bị mất tu vi, gặp sư phụ trong chiếc nhẫn và học luyện đan"
a = get("search/embedding",query=term,limit=3,page=1)
b = get("search/meili",query=term,limit=3,page=1)
c = get("search/embedding",query=term,limit=3,page=2)
def ids(result):
    return [x["id"] for x in result["data"]]
assert len(set(ids(a))) == 3 and ids(a)==ids(b)
assert len(set(ids(c))) == 3 and set(ids(a)).isdisjoint(ids(c))
assert a["pagination"]["total_items"] >= int(sys.argv[2]) and c["pagination"]["page"]==2
assert get("books",limit=1)["data"]
print("indexed",a["pagination"]["total_items"],"first",ids(a),flush=True)
