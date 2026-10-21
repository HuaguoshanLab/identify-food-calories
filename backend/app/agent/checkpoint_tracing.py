"""Payload-free instrumentation of the lifespan-owned checkpoint storage port."""

from collections.abc import AsyncIterator
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from app.core.tracing import TracingRuntime, traced


class TracedCheckpointSaver(BaseCheckpointSaver[Any]):
    def __init__(self, delegate: Any, tracing: TracingRuntime) -> None:
        super().__init__(serde=delegate.serde)
        self._delegate = delegate
        self._tracing = tracing

    @property
    def config_specs(self) -> list:
        return self._delegate.config_specs

    def get_next_version(self, current: Any, channel: Any) -> Any:
        return self._delegate.get_next_version(current, channel)

    @traced("checkpoint.read")
    async def aget_tuple(self, config: Any) -> Any:
        return await self._delegate.aget_tuple(config)

    @traced("checkpoint.write")
    async def aput(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
        return await self._delegate.aput(config, checkpoint, metadata, new_versions)

    @traced("checkpoint.writes")
    async def aput_writes(self, config: Any, writes: Any, task_id: Any, task_path: str = "") -> None:
        await self._delegate.aput_writes(config, writes, task_id, task_path)

    @traced("checkpoint.delete")
    async def adelete_thread(self, thread_id: str) -> None:
        await self._delegate.adelete_thread(thread_id)

    async def alist(self, config: Any, **kwargs: Any) -> AsyncIterator[Any]:
        with self._tracing.span("checkpoint.list", {}):
            async for checkpoint in self._delegate.alist(config, **kwargs):
                yield checkpoint

    async def aget_delta_channel_history(self, **kwargs: Any) -> Any:
        with self._tracing.span("checkpoint.read", {}):
            return await self._delegate.aget_delta_channel_history(**kwargs)
