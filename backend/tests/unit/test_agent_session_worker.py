import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.agent.api import _service_scope


def test_session_lifetime_stays_on_one_thread_and_cancellation_drains_query():
    identities = []
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    class Session:
        def __init__(self):
            identities.append(threading.get_ident())

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            assert finished.is_set()
            identities.append(threading.get_ident())

    def query():
        identities.append(threading.get_ident())
        entered.set()
        assert release.wait(2), "query blocked event loop"
        finished.set()

    async def scenario():
        main_thread = threading.get_ident()
        async with _service_scope(SimpleNamespace(session_factory=Session)) as service:
            task = asyncio.create_task(service.run_sync(query))
            try:
                while not entered.is_set():
                    await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert len(identities) == 3
        assert len(set(identities)) == 1
        assert identities[0] != main_thread

    asyncio.run(scenario())
