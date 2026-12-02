import asyncpg

from .config import Settings


async def create_pool(settings: Settings, **kwargs) -> asyncpg.Pool:
    return await asyncpg.create_pool(settings.database_url, min_size=1, max_size=kwargs.pop("max_size", 5), **kwargs)
