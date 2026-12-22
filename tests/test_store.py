import time

from store import ExpiringStore, LRUCache, RateLimiter


def test_expiring_store_forgets_old_entries():
    store = ExpiringStore(ttl=60)
    store.put("a", 1)
    store.put("b", 2, ttl=-1)
    assert store.get("a") == 1 and store.get("b") is None and "b" not in store
    assert list(store) == ["a"] and len(store) == 1
    assert store.pop("a") == 1 and store.pop("a") is None


def test_falsy_values_still_count_as_present():
    store = ExpiringStore(ttl=60)
    store["empty"] = {}
    assert "empty" in store and store["empty"] == {}


def test_store_is_bounded_and_drops_the_oldest():
    store = ExpiringStore(ttl=60, max_items=3)
    for i in range(5):
        store.put(i, i)
    assert sorted(store) == [2, 3, 4]


def test_expired_entries_are_swept(monkeypatch):
    import store as store_module
    store = ExpiringStore(ttl=60)
    store.put("old", 1, ttl=-1)
    monkeypatch.setattr(store_module, "SWEEP_SECONDS", -1)
    store.put("new", 2)
    assert "old" not in store._items


def test_lru_cache_keeps_what_is_used():
    cache = LRUCache(ttl=60, max_items=2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.get("a")          # a is now the most recently used
    cache.put("c", 3)
    assert sorted(cache) == ["a", "c"]


def test_rate_limiter_counts_per_key():
    limiter = RateLimiter(window=60)
    assert [limiter.hit("x", 2) for _ in range(3)] == [True, True, False]
    assert limiter.hit("y", 2) is True


def test_rate_limiter_window_slides():
    limiter = RateLimiter(window=0.05)
    assert limiter.hit("x", 1) and not limiter.hit("x", 1)
    time.sleep(0.06)
    assert limiter.hit("x", 1)
