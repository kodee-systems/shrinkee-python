"""An event loop on a thread of its own, so that the blocking client also works where a loop already runs."""

from __future__ import annotations

import asyncio
import concurrent.futures
import sys
import threading
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar

T = TypeVar("T")


class LoopThread:
    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._serve, name="shrinkee", daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        asyncio.set_event_loop(self._loop)
        while True:
            try:
                self._loop.run_forever()
                return
            except (KeyboardInterrupt, SystemExit):
                continue  # The task keeps it too, and the waiting caller receives it from there.

    def run(self, coroutine: Coroutine[Any, Any, T]) -> T:
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        while not future.done():
            # On Windows a wait without a limit cannot be interrupted with Ctrl+C.
            concurrent.futures.wait([future], timeout=0.1)
        return future.result()

    def close(self, last: Callable[[], Awaitable[None]] | None = None) -> None:
        """Cancel what still runs, await ``last`` and end the thread."""

        # At interpreter exit the daemon thread no longer runs, and waiting for it would hang.
        if sys.is_finalizing():
            return
        try:
            self.run(_settle(last))
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join()
            self._loop.close()


async def _settle(last: Callable[[], Awaitable[None]] | None) -> None:
    others = asyncio.all_tasks() - {asyncio.current_task()}
    for task in others:
        if task is not None:
            task.cancel()
    await asyncio.gather(*(task for task in others if task is not None), return_exceptions=True)
    if last is not None:
        await last()
    await asyncio.get_running_loop().shutdown_default_executor()


def run_in_thread(coroutine: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` that may be called from a running event loop, as in a notebook."""

    loop = LoopThread()
    try:
        return loop.run(coroutine)
    finally:
        loop.close()
