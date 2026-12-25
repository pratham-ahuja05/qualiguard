"""Make concurrency tests deterministic instead of hoping threads overlap."""

import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, text


@contextmanager
def held_lock(engine: Engine, table: str, row_id) -> Iterator[Callable[[], None]]:
    """Lock a row on a separate connection until the yielded function is called."""
    with engine.connect() as connection:
        connection.execute(text(f"SELECT 1 FROM {table} WHERE id = :id FOR UPDATE"), {"id": row_id})
        yield connection.rollback


def wait_for_blocked(engine: Engine, expected: int, timeout: float = 4) -> set[int]:
    """Return the backend PIDs once `expected` separate connections wait on a lock."""
    deadline = time.monotonic() + timeout
    pids: set[int] = set()
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            pids = set(connection.scalars(text("SELECT pid FROM pg_locks WHERE NOT granted")))
        if len(pids) >= expected:
            return pids
        time.sleep(0.02)
    raise AssertionError(f"Only {len(pids)} of {expected} connections were waiting")


def race(engine: Engine, table: str, row_id, calls: Sequence[Callable[[], Any]]) -> list[Any]:
    """Queue every call behind one held row lock, then release them together."""
    with ThreadPoolExecutor(len(calls)) as pool, held_lock(engine, table, row_id) as release:
        futures = [pool.submit(call) for call in calls]
        try:
            assert len(wait_for_blocked(engine, len(calls))) == len(calls)
        finally:
            release()
        return [future.result(timeout=15) for future in futures]
