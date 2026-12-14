import asyncio
from time import monotonic

from redis.exceptions import ConnectionError

from app.core.config import settings
from app.dashboard import router
from app.dashboard.report import demo_report
from app.dashboard.snapshot import build_snapshot_from_report, pack_snapshot, unpack_snapshot


class FakeRedis:
    def __init__(self):
        self.store = {}
        self.mutex = asyncio.Lock()

    def lock(self, name, **options):
        return self.mutex

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex):
        self.store[key] = value

    async def pttl(self, key):
        return 400_000


class DownRedis:
    def lock(self, name, **options):
        raise ConnectionError("redis is down")


def count_builds(monkeypatch, redis):
    builds = []

    async def compute(session):
        builds.append(session)
        await asyncio.sleep(0)
        return build_snapshot_from_report(demo_report())

    monkeypatch.setattr(router, "compute", compute)
    monkeypatch.setattr(router, "shared_redis", redis)
    return builds


def test_unpacked_snapshot_serves_the_same_responses():
    built = build_snapshot_from_report(demo_report())
    loaded = unpack_snapshot(pack_snapshot(built))

    for query in ({}, {"status": "Đang ra", "issue": "count"}, {"genre": "Tiên Hiệp"}, {"search": "a", "page": 2}):
        assert router.JSONResponse(loaded.view(**query)).body == router.JSONResponse(built.view(**query)).body
    assert (loaded.data, loaded.html) == (built.data, built.html)


async def test_public_data_stays_readable_after_a_compressed_request(client, monkeypatch):
    monkeypatch.setattr(router, "public_snapshot", build_snapshot_from_report(demo_report()))
    monkeypatch.setattr(router, "public_expires", monotonic() + router.PUBLIC_TTL)

    for encoding in ("gzip", "gzip", "identity"):
        response = await client.get(
            f"{settings.API_V1_STR}/dashboard/public", headers={"Accept-Encoding": encoding}
        )
        assert response.headers.get("content-encoding", "identity") == encoding
        assert response.headers["cache-control"] == "public, max-age=60"
        assert len(response.json()["books"]) == 40


async def test_four_workers_build_the_snapshot_once(monkeypatch):
    builds = count_builds(monkeypatch, FakeRedis())

    results = await asyncio.gather(*(router.load_or_compute(worker) for worker in range(4)))

    assert len(builds) == 1
    assert len({snapshot.data for snapshot, _ in results}) == 1
    # Whoever loads it keeps it only for as long as the shared copy lives.
    assert sorted(ttl for _, ttl in results) == [401, 401, 401, router.PUBLIC_TTL]


async def test_worker_builds_its_own_snapshot_when_redis_is_down(monkeypatch):
    builds = count_builds(monkeypatch, DownRedis())

    snapshot, ttl = await router.load_or_compute("session")

    assert (len(builds), len(snapshot.books), ttl) == (1, 40, router.PUBLIC_TTL)
