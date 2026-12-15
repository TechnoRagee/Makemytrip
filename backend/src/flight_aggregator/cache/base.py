"""
Abstract Base Cache interface.
"""

from abc import ABC, abstractmethod
from typing import Any, Optional


class BaseCache(ABC):
    @abstractmethod
    async def get(self, key: str) -> Optional[Any]:
        """Retrieve value by key. Returns None if not found or expired."""
        pass

    @abstractmethod
    async def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        """Store key-value pair with optional TTL in seconds."""
        pass

    @abstractmethod
    async def generation(self) -> Optional[str]:
        """Marker that changes whenever cached data is invalidated. None if the cache is unreachable."""
        pass

    @abstractmethod
    async def set_if_generation(self, key: str, value: Any, ttl_seconds: int, generation: str) -> bool:
        """Store the value only if nothing was invalidated since `generation` was read."""
        pass

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove key from cache."""
        pass

    @abstractmethod
    async def delete_pattern(self, pattern: str) -> int:
        """Remove all keys matching glob pattern cleanly without flushing unrelated DBs."""
        pass

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """Check if key exists and is unexpired."""
        pass

    @abstractmethod
    async def clear(self) -> None:
        """Clear all cached entries."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if cache service is alive and healthy."""
        pass
