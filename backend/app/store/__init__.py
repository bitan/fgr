"""Repository selection.

FACEGATE_STORE=memory (default) needs nothing installed.
FACEGATE_STORE=postgres needs db/schema.sql and db/seed.sql applied and
DATABASE_URL set.
"""

from ..config import settings
from .memory import MemoryRepository, get_repo, reset_repo

MODEL_VERSION = "1.0.0"

_postgres = None


def get_store():
    global _postgres
    if settings.store == "memory":
        return get_repo()
    if _postgres is None:
        from .postgres import PostgresRepository
        _postgres = PostgresRepository(settings.database_url, MODEL_VERSION)
    return _postgres


def reset_store():
    """Empty the operational store, keeping reference data.

    Tests and demos call this between runs. In postgres mode it truncates the
    operational tables; reference rows (policies, keys, models, gate 1) stay,
    because they are configuration, not data.
    """
    if settings.store == "memory":
        return reset_repo()
    get_store().reset()
    return None


def store_health() -> dict:
    store = get_store()
    if store.name == "postgres":
        return {"store": "postgres", **store.health()}
    return {"store": "memory", "persons": len(store.persons),
            "templates": len(store.templates), "events": len(store.events)}


__all__ = ["get_store", "store_health", "reset_store", "MemoryRepository",
           "reset_repo", "MODEL_VERSION"]
