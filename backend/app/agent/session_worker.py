"""Keep each synchronous Agent Session on one worker for its entire lifetime."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


class SessionWorker:
    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-session")

    async def run(self, action: Callable[[], T]) -> T:
        context = copy_context()
        future = asyncio.get_running_loop().run_in_executor(self._executor, context.run, action)
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # Closing a Session while its query still runs is unsafe. Drain the operation
            # before request cleanup; cancellation does not stop a synchronous DB driver.
            try:
                await asyncio.shield(future)
            finally:
                raise

    def close(self) -> None:
        self._executor.shutdown(wait=True)
