"""Shared asyncpg pool + supabase-py Auth-admin client for Supabase.

Data queries go through the asyncpg pool (``get_pool``), preserving prepared
statements. The supabase-py client (``get_supabase_client``) is reserved for
Auth admin and Storage calls only.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

import asyncpg
from supabase import Client, create_client


_pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    """Return the shared asyncpg pool to Supabase, creating it on first call.

    Reads the connection URL from the SUPABASE_DB_URL environment variable
    and surfaces a clear KeyError if the variable is missing.
    """
    global _pool
    if _pool is None:
        url = os.environ["SUPABASE_DB_URL"]
        _pool = await asyncpg.create_pool(url, min_size=1, max_size=2)
    return _pool


async def close_pool() -> None:
    """Close the shared asyncpg pool if it has been created.

    Safe to call multiple times or before the pool is initialised.
    """
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    """Return a cached service-role supabase-py client for Auth admin / Storage.

    NOT for data queries -- those go through get_pool. Reads SUPABASE_URL
    and SUPABASE_SERVICE_ROLE_KEY from the environment.
    """
    url = os.environ["SUPABASE_URL"]
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    return create_client(url, key)
