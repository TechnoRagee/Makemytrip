"""
Unit tests for caching layer.
"""

import asyncio
import pytest
from flight_aggregator.cache.memory_cache import MemoryCache


@pytest.mark.asyncio
async def test_memory_cache_get_set():
    cache = MemoryCache()
    await cache.set("test_key", {"foo": "bar"}, ttl_seconds=60)
    
    val = await cache.get("test_key")
    assert val == {"foo": "bar"}
    assert await cache.exists("test_key") is True

    await cache.delete("test_key")
    assert await cache.get("test_key") is None
    assert await cache.exists("test_key") is False


@pytest.mark.asyncio
async def test_memory_cache_ttl_expiration():
    cache = MemoryCache()
    # 1 second TTL
    await cache.set("quick_key", "expires_soon", ttl_seconds=1)
    assert await cache.get("quick_key") == "expires_soon"
    
    # Wait for TTL to pass
    await asyncio.sleep(1.1)
    assert await cache.get("quick_key") is None
